from __future__ import annotations

import logging
from typing import Any

import sentry_sdk
from django.conf import settings
from sentry_sdk.scope import Scope, use_scope

logger = logging.getLogger(__name__)

OVERFLOW_MESSAGE = "Transaction overflowed the Postgres savepoint cache"

_overflow_scope: Scope | None = None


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
        default_integrations=False,
        auto_enabling_integrations=False,
        data_collection={"user_info": False, "stack_frame_variables": False},
        attach_stacktrace=True,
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


def report_savepoint_overflow(tags: dict[str, str]) -> None:
    if _overflow_scope is None:
        return
    event_tags = dict(tags)
    if settings.SENTRY_LOCAL_CELL:
        event_tags["sentry_region"] = settings.SENTRY_LOCAL_CELL
    active_trace = sentry_sdk.get_current_scope().get_trace_context()
    trace_ids = {"trace_id": active_trace.get("trace_id"), "span_id": active_trace.get("span_id")}
    event: dict[str, Any] = {
        "message": OVERFLOW_MESSAGE,
        "level": "warning",
        "tags": event_tags,
        "contexts": {"trace": trace_ids},
    }
    # Capturing with no scope keeps the active request, user and breadcrumbs out of the event.
    # use_scope only makes stack frames follow this client's data_collection, so no local variables are sent.
    with use_scope(_overflow_scope):
        _overflow_scope.client.capture_event(event)
