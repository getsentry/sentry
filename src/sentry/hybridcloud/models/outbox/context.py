from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Generator

from django.db.transaction import Atomic
from taskbroker_client.state import current_task

from sentry import options
from sentry.app import env
from sentry.db.postgres.transactions import enforce_constraints
from sentry.silo.safety import unguarded_write
from sentry.utils import metrics

logger = logging.getLogger(__name__)


class OutboxContext(threading.local):
    depth: int = 0
    """The number of outbox_context blocks open on this thread."""
    flush_override: bool | None = None
    """The flush flag a caller passed to an enclosing outbox_context, or None if none did."""
    drain_soon: bool = False
    """Whether this or an enclosing outbox_context asked for a drain task on commit."""

    @property
    def flushing_enabled(self) -> bool | None:
        """Whether outbox saves drain on commit; None outside any outbox_context."""
        if self.depth == 0:
            return None

        # 1. A flag was passed to this context, or 2. to an enclosing one: use it
        if self.flush_override is not None:
            return self.flush_override

        # 3. No caller passed a flag: flush
        return True


_outbox_context = OutboxContext()


def _current_caller() -> str:
    """The endpoint (method:url_name) or task running a synchronous drain."""
    request = env.request
    if request is not None and request.resolver_match is not None:
        if request.resolver_match.url_name:
            url_name = request.resolver_match.url_name
        else:
            url_name = "unknown"
        return f"{request.method}:{url_name}"
    task = current_task()
    if task is not None:
        return task.taskname
    return "unknown"


def _report_context_depth(depth: int) -> None:
    # Reporting must never block the write.
    try:
        min_depth = options.get("hybridcloud.outbox.context_depth_metric.min_depth")
        if min_depth <= 0 or depth < min_depth:
            return
        tags = {"depth": str(depth), "caller": _current_caller()}
        metrics.incr("outbox.context.depth", tags=tags, sample_rate=1.0)
    except Exception:
        logger.exception("outbox.context_depth_metric.failed")


def get_outbox_flush_override() -> bool | None:
    """The flush flag a caller passed to an enclosing outbox_context, or None if none did."""
    return _outbox_context.flush_override


def outbox_flush_override_or(default: bool) -> bool:
    override = _outbox_context.flush_override
    if override is None:
        return default
    return override


@contextlib.contextmanager
def outbox_context(
    inner: Atomic | None = None,
    flush: bool | None = None,
    check_constraints: bool = True,
    drain_soon: bool = False,
) -> Generator[Atomic | None]:
    """
    With *inner*, deferred constraints are checked when it exits so callers can catch
    IntegrityErrors from their own writes. This checks every deferred constraint pending in
    the whole transaction, not just those from writes in this block; pass
    ``check_constraints=False`` to leave them to the outer commit.

    With ``drain_soon=True``, each outbox saved here or in a nested context enqueues a
    task on commit that drains its shard, instead of waiting for the next scheduled drain.
    It has no effect on outboxes that flush, so pass ``flush=False`` unless the model
    already defaults to it.
    """
    assert inner or not drain_soon, "drain_soon requires a transaction"

    original_depth = _outbox_context.depth
    original_override = _outbox_context.flush_override
    original_drain_soon = _outbox_context.drain_soon
    depth = original_depth + 1

    # Without a flag of our own, keep the one an enclosing caller passed
    if flush is None:
        flush = original_override
    if original_drain_soon:
        drain_soon = True

    assert flush is False or inner, "Must either set a transaction or flush=False"

    if inner:
        assert inner.using is not None
        txn: contextlib.AbstractContextManager[None]
        if check_constraints:
            txn = enforce_constraints(inner)
        else:
            txn = inner
        with unguarded_write(using=inner.using), txn:
            _report_context_depth(depth)
            _outbox_context.depth = depth
            _outbox_context.flush_override = flush
            _outbox_context.drain_soon = drain_soon
            try:
                yield inner
            finally:
                _outbox_context.depth = original_depth
                _outbox_context.flush_override = original_override
                _outbox_context.drain_soon = original_drain_soon
    else:
        _report_context_depth(depth)
        _outbox_context.depth = depth
        _outbox_context.flush_override = flush
        _outbox_context.drain_soon = drain_soon
        try:
            yield None
        finally:
            _outbox_context.depth = original_depth
            _outbox_context.flush_override = original_override
            _outbox_context.drain_soon = original_drain_soon
