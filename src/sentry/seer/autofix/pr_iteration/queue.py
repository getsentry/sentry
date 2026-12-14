from __future__ import annotations

import logging
from collections.abc import Sequence

from pydantic import BaseModel, PrivateAttr, ValidationError

from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.pr_iteration.feedback import Feedback, feedback_kind
from sentry.seer.autofix.pr_iteration.logs import PrIterationLogContext
from sentry.utils import metrics
from sentry.utils.redis import load_redis_script, redis_clusters

logger = logging.getLogger(__name__)

drain_list_into = load_redis_script("utils/drain_list_into.lua")
move_list_items_to_front = load_redis_script("utils/move_list_items_to_front.lua")
read_lists = load_redis_script("utils/read_lists.lua")

_QUEUE_TTL_SECONDS = 60 * 60 * 24
# Matches the consume task's processing deadline.
_IN_FLIGHT_TTL_SECONDS = 60
_REDIS_CLUSTER = "default"


class QueuedAutofixFeedback(BaseModel):
    organization_id: int
    group_id: int
    feedback: Feedback
    referrer: AutofixReferrer
    actor_user_id: int | None = None
    # The exact Redis string: LREM matches by value, and re-serializing may differ.
    _raw: str | None = PrivateAttr(default=None)


def _feedback_queue_key(run_id: int) -> str:
    return f"autofix:feedback:{run_id}"


def _in_flight_key(run_id: int) -> str:
    # The hash tag puts this key in the queue key's cluster slot, for the Lua scripts.
    return f"{{{_feedback_queue_key(run_id)}}}:inflight"


def enqueue_autofix_feedback(
    *,
    log_ctx: PrIterationLogContext,
    run_id: int,
    organization_id: int,
    group_id: int,
    feedback: Feedback,
    referrer: AutofixReferrer,
    run_state: SeerRunState,
    actor_user_id: int | None = None,
) -> None:
    """Push one feedback item onto the run's queue. Unconditional.

    Nothing is filtered here: feedback that turns out to be stale or over the
    cap is still queued, so that every item reaches ``should_trigger`` and the
    reason it went nowhere is written down rather than dropped on arrival.
    ``should_consume`` and ``automated_iteration_allowed`` keep such items out
    of the agent at drain time.
    """
    item = QueuedAutofixFeedback(
        organization_id=organization_id,
        group_id=group_id,
        feedback=feedback,
        referrer=referrer,
        actor_user_id=actor_user_id,
    )

    redis = redis_clusters.get(_REDIS_CLUSTER)
    key = _feedback_queue_key(run_id)
    with redis.pipeline() as pipe:
        pipe.rpush(key, item.json())
        pipe.expire(key, _QUEUE_TTL_SECONDS)
        pipe.execute()

    metrics.incr(
        "autofix.pr_iteration.step",
        tags={
            "checkpoint": "enqueued",
            "referrer": referrer.value,
            "feedback_kind": feedback_kind([feedback]),
        },
        sample_rate=1.0,
    )

    # Emitted after the push so ``queued`` means the feedback is actually in
    # Redis.
    log_ctx.info(
        "autofix.pr_iteration.feedback.queue",
        outcome="queued",
        feedback_source=feedback.source.type,
        feedback_id=feedback.feedback_id,
        referrer=referrer.value,
        actor_user_id=actor_user_id,
        **feedback.source.log_fields(run_state),
    )


def requeue_autofix_feedback(run_id: int, items: Sequence[QueuedAutofixFeedback]) -> None:
    """Move popped items back to the front of the queue, in their original order."""
    if not items:
        return

    move_list_items_to_front(
        [_in_flight_key(run_id), _feedback_queue_key(run_id)],
        [_QUEUE_TTL_SECONDS, *(_redis_value(item) for item in items)],
        redis_clusters.get(_REDIS_CLUSTER),
    )


def record_skipped_autofix_feedback(
    *,
    log_ctx: PrIterationLogContext,
    feedback: Feedback,
    reason: str,
    referrer: AutofixReferrer,
    run_state: SeerRunState,
) -> None:
    """Say why a feedback item was never queued.

    The counterpart of ``enqueue_autofix_feedback``'s ``queued`` line, for
    feedback the project gate turned away before it reached the queue.
    """
    metrics.incr(
        "autofix.pr_iteration.step",
        tags={
            "checkpoint": "skipped",
            "reason": reason,
            "referrer": referrer.value,
            "feedback_kind": feedback_kind([feedback]),
        },
        sample_rate=1.0,
    )
    log_ctx.info(
        "autofix.pr_iteration.feedback.queue",
        outcome="skipped",
        reason=reason,
        feedback_source=feedback.source.type,
        feedback_id=feedback.feedback_id,
        referrer=referrer.value,
        **feedback.source.log_fields(run_state),
    )


def clear_queued_autofix_feedback(run_id: int) -> None:
    client = redis_clusters.get(_REDIS_CLUSTER)
    client.delete(_feedback_queue_key(run_id))
    client.delete(_in_flight_key(run_id))


def _redis_value(item: QueuedAutofixFeedback) -> str:
    return item._raw if item._raw is not None else item.json()


def _parse_queued_item(raw_item: str) -> QueuedAutofixFeedback | None:
    try:
        item = QueuedAutofixFeedback.parse_raw(raw_item)
    except (ValidationError, ValueError):
        logger.warning("autofix.feedback_queue.skipped_unparseable_item")
        return None
    item._raw = raw_item
    return item


def count_queued_autofix_feedback(run_id: int) -> int:
    """How many items are on this run's queue, without reading or removing them."""
    return redis_clusters.get(_REDIS_CLUSTER).llen(_feedback_queue_key(run_id))


def _parse_queued_items(raw_items: Sequence[str]) -> list[QueuedAutofixFeedback]:
    return [item for item in (_parse_queued_item(raw) for raw in raw_items) if item is not None]


def _read_list(key: str) -> list[QueuedAutofixFeedback]:
    return _parse_queued_items(redis_clusters.get(_REDIS_CLUSTER).lrange(key, 0, -1))


def peek_queued_autofix_feedback(run_id: int) -> list[QueuedAutofixFeedback]:
    return _read_list(_feedback_queue_key(run_id))


def peek_in_flight_autofix_feedback(run_id: int) -> list[QueuedAutofixFeedback]:
    """Popped feedback that Seer may not have recorded yet. For display only."""
    return _read_list(_in_flight_key(run_id))


def peek_queued_and_in_flight_autofix_feedback(
    run_id: int,
) -> tuple[list[QueuedAutofixFeedback], list[QueuedAutofixFeedback]]:
    """Read both lists in one step, so an item moving between them isn't missed."""
    queued, in_flight = read_lists(
        [_feedback_queue_key(run_id), _in_flight_key(run_id)],
        [],
        redis_clusters.get(_REDIS_CLUSTER),
    )
    return _parse_queued_items(queued), _parse_queued_items(in_flight)


def pop_queued_autofix_feedback(run_id: int) -> list[QueuedAutofixFeedback]:
    """Drain the queue into the in-flight list, which the UI shows until Seer has the items.

    Release or requeue any item that won't reach Seer. The rest expire.
    """
    client = redis_clusters.get(_REDIS_CLUSTER)
    raw_items = drain_list_into(
        [_feedback_queue_key(run_id), _in_flight_key(run_id)],
        [_IN_FLIGHT_TTL_SECONDS],
        client,
    )

    return _parse_queued_items(raw_items)


def release_in_flight_autofix_feedback(run_id: int, items: Sequence[QueuedAutofixFeedback]) -> None:
    """Stop showing popped feedback that won't reach Seer. Display only, so never raises."""
    if not items:
        return

    key = _in_flight_key(run_id)
    try:
        with redis_clusters.get(_REDIS_CLUSTER).pipeline() as pipe:
            for item in items:
                pipe.lrem(key, 1, _redis_value(item))
            pipe.execute()
    except Exception:
        logger.warning("autofix.feedback_queue.release_in_flight_failed", exc_info=True)
