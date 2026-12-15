from __future__ import annotations

import contextlib
import logging
import signal
import threading
from collections.abc import Iterator

import sentry_sdk
from django.conf import settings
from sentry_sdk.scope import Scope, use_scope
from sentry_sdk.types import Event, Hint

logger = logging.getLogger(__name__)

OVERFLOW_MESSAGE = "Transaction overflowed the Postgres savepoint cache"

_overflow_scope: Scope | None = None


def _keep_only_overflow_events(event: Event, hint: Hint) -> Event | None:
    # An error logged on this thread while use_scope is active would arrive here with the user and tags attached.
    if event.get("message") != OVERFLOW_MESSAGE:
        return None
    return event


def _build_overflow_scope(dsn: str) -> Scope:
    sdk_config = settings.SENTRY_SDK_CONFIG
    version = sdk_config.get("release")
    if version is None:
        release = None
    else:
        release = f"backend@{version}"
    client = sentry_sdk.Client(
        dsn=dsn,
        release=release,
        environment=sdk_config.get("environment"),
        project_root=sdk_config.get("project_root"),
        in_app_include=sdk_config.get("in_app_include"),
        keep_alive=sdk_config.get("keep_alive"),
        default_integrations=False,
        auto_enabling_integrations=False,
        data_collection={"user_info": False, "stack_frame_variables": False},
        attach_stacktrace=True,
        before_send=_keep_only_overflow_events,
    )
    scope = Scope()
    scope.set_client(client)
    return scope


def setup_overflow_client() -> None:
    global _overflow_scope
    dsn = settings.SENTRY_SAVEPOINT_OVERFLOW_DSN
    if not dsn:
        return
    try:
        _overflow_scope = _build_overflow_scope(dsn)
    except Exception:
        logger.exception("savepoint_overflow.client_setup_failed")


def _alarm_is_set() -> bool:
    seconds_left, _ = signal.getitimer(signal.ITIMER_REAL)
    return seconds_left > 0


@contextlib.contextmanager
def _preserve_task_deadline() -> Iterator[None]:
    # The SDK swallows any exception raised inside it, and a task's deadline alarm only rings once.
    on_main_thread = threading.current_thread() is threading.main_thread()
    alarm_was_set = on_main_thread and _alarm_is_set()
    try:
        yield
    finally:
        if alarm_was_set and not _alarm_is_set():
            signal.raise_signal(signal.SIGALRM)


def report_savepoint_overflow(tags: dict[str, str]) -> None:
    if _overflow_scope is None:
        return
    event_tags = dict(tags)
    if settings.SENTRY_LOCAL_CELL:
        event_tags["sentry_region"] = settings.SENTRY_LOCAL_CELL
    # Sentry shows an event's transaction as its issue's culprit.
    # A process runs tasks, serves requests or consumes Kafka, so at most one of these is set.
    culprit = tags["taskname"]
    if culprit == "none":
        culprit = tags["view"]
    if culprit == "none":
        culprit = tags["consumer_name"]
    with _preserve_task_deadline():
        active_trace = sentry_sdk.get_current_scope().get_trace_context()
        trace_ids = {
            "trace_id": active_trace.get("trace_id"),
            "span_id": active_trace.get("span_id"),
        }
        event: Event = {
            "message": OVERFLOW_MESSAGE,
            "level": "warning",
            "transaction": culprit,
            "tags": event_tags,
            "contexts": {"trace": trace_ids},
        }
        # Capturing with no scope keeps the active request, user and breadcrumbs out of the event.
        # use_scope only makes stack frames follow this client's data_collection, so no local variables are sent.
        with use_scope(_overflow_scope):
            _overflow_scope.client.capture_event(event)
