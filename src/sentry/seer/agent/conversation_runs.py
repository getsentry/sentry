from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

from django.conf import settings
from django.db import IntegrityError, connections, router, transaction
from django.db.models import QuerySet
from django.utils import timezone
from psycopg2.errors import UniqueViolation
from pydantic import BaseModel
from urllib3 import BaseHTTPResponse
from urllib3.exceptions import HTTPError

from sentry.hybridcloud.models.outbox import OutboxDatabaseError, OutboxFlushError, outbox_context
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.models.organization import Organization
from sentry.seer import signed_seer_api
from sentry.seer.agent.client_utils import _sanitize_json_strings
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.utils.safe import get_path
from sentry.viewer_context import ViewerContext, get_viewer_context, viewer_context_scope

logger = logging.getLogger(__name__)

SEER_TIMEOUT = 10
CONVERSATION_ID_RE = re.compile(r"[A-Za-z0-9_-]+")

RUN_TYPE_BY_AGENT = {
    "chat": SeerRunType.EXPLORER,
    "assisted_query": SeerRunType.ASSISTED_QUERY,
}


class ConversationCreate(BaseModel):
    agent: str
    body: dict[str, Any]
    query: dict[str, str]
    idempotency_key: str
    viewer_context: dict[str, Any]

    def retry_key(self, viewer: ViewerContext) -> bytes:
        actor = viewer.actor
        scope = f"seer:conversation:{viewer.organization_id}:{self.agent}:{actor.type.value}:{actor.actor_id}"
        return hashlib.blake2b(f"{scope}:{self.idempotency_key}".encode(), digest_size=16).digest()


class ConversationResponse(NamedTuple):
    status: int
    data: Any
    retryable: bool = False

    @property
    def conversation_id(self) -> str | None:
        if self.status != 201:
            return None
        value = get_path(self.data, "conversation", "id")
        if isinstance(value, str) and len(value) <= 255 and CONVERSATION_ID_RE.fullmatch(value):
            return value
        return None


@dataclass
class _InlineResult:
    run_id: int | None = None
    response: ConversationResponse | None = None


# CellOutbox discards signal return values. Only an inline drain has a caller waiting
# for the first message and HTTP status. A worker needs only the persisted link.
_inline_result: ContextVar[_InlineResult | None] = ContextVar("seer_create_result", default=None)


def forward_to_seer(agent: str, send: Callable[[], BaseHTTPResponse]) -> ConversationResponse:
    if not settings.SEER_AUTOFIX_URL:
        return ConversationResponse(503, {"detail": "Seer is not configured."}, retryable=True)

    try:
        response = send()
    except HTTPError:
        logger.warning("seer.agent_conversations.request_failed", exc_info=True)
        return ConversationResponse(502, {"detail": "Seer is unavailable."}, retryable=True)

    if response.status >= 500:
        logger.warning(
            "seer.agent_conversations.error_response",
            extra={"status": response.status, "agent": agent},
        )
    try:
        data = response.json()
    except ValueError:
        if response.status < 300:
            logger.warning(
                "seer.agent_conversations.invalid_response",
                extra={"status": response.status, "agent": agent},
            )
            return ConversationResponse(502, {"detail": "Seer is unavailable."})
        data = {"detail": "Seer returned an error."}
    return ConversationResponse(
        response.status, data, retryable=response.status == 429 or response.status >= 500
    )


def _send_create(
    run: SeerRun, request: ConversationCreate, viewer: ViewerContext
) -> ConversationResponse:
    body = {**request.body, "sentry_run_id": str(run.uuid)}
    body.pop("sentryRunId", None)
    with viewer_context_scope(viewer):
        return forward_to_seer(
            request.agent,
            lambda: signed_seer_api.make_agent_conversations_request(
                "POST",
                request.agent,
                None,
                query=request.query,
                body=body,
                timeout=SEER_TIMEOUT,
                viewer_context={"organization_id": run.organization_id, "user_id": run.user_id},
                idempotency_key=request.idempotency_key,
            ),
        )


def deliver_conversation(run_id: int, payload: object) -> None:
    # The object identifier is the trusted run PK from the cell outbox.
    run = SeerRun.objects.get_or_none(
        id=run_id,
        mirror_status=SeerRunMirrorStatus.PENDING,
        conversation_id__isnull=True,
        extras__has_key="harness_create_key",
    )
    if run is None:
        return

    try:
        request = ConversationCreate.parse_obj(payload)
        viewer = ViewerContext.deserialize(request.viewer_context)
        if (
            viewer.organization_id != run.organization_id
            or run.user_id is None
            or viewer.actor.user_id != run.user_id
            or RUN_TYPE_BY_AGENT.get(request.agent) != run.type
            or request.retry_key(viewer).hex() != run.extras["harness_create_key"]
        ):
            raise ValueError("Mismatched conversation identity")
    except (TypeError, ValueError):
        logger.warning("seer.agent_conversations.invalid_payload", extra={"run_id": run_id})
        finish_conversation_run(run, None)
        return

    response = _send_create(run, request, viewer)
    result = _inline_result.get()
    if result is not None and result.run_id == run.id:
        # The caller can still use Seer's response if recording the link fails.
        result.response = response
    if response.retryable:
        # Roll back this drain, keeping the original outbox payload for a retry.
        raise RuntimeError(f"Seer conversation create failed with status {response.status}")
    conversation_id = response.conversation_id
    if response.status == 201 and conversation_id is None:
        logger.warning("seer.agent_conversations.invalid_conversation_id", extra={"run_id": run_id})
    finish_conversation_run(run, conversation_id)


def legacy_runs(organization: Organization) -> QuerySet[SeerRun]:
    # Pending and failed harness creates have no conversation ID yet.
    return SeerRun.objects.filter(organization=organization, conversation_id__isnull=True).exclude(
        extras__has_key="harness_create_key"
    )


def reserve_conversation_run(request: ConversationCreate, *, flush: bool = True) -> SeerRun:
    viewer = ViewerContext.deserialize(request.viewer_context)
    key = request.retry_key(viewer)
    marker = {"harness_create_key": key.hex()}
    using = router.db_for_write(SeerRun)
    with outbox_context(transaction.atomic(using=using), flush=flush):
        # No row exists to lock on the first attempt. Release this lock before dispatch.
        with connections[using].cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s)", [int.from_bytes(key[:8], "big", signed=True)]
            )

        run, created = SeerRun.objects.get_or_create(
            organization_id=viewer.organization_id,
            user_id=viewer.actor.user_id,
            type=RUN_TYPE_BY_AGENT[request.agent],
            extras__contains=marker,
            defaults={"extras": marker, "last_triggered_at": timezone.now},
        )
        result = _inline_result.get()
        if result is not None:
            result.run_id = run.id
        if run.conversation_id is not None:
            return run

        outbox = OutboxCategory.SEER_CONVERSATION_CREATE.as_cell_outbox(model=run)
        if not created and run.mirror_status == SeerRunMirrorStatus.PENDING:
            # Coalescing a second payload could replace the original first message.
            if flush:
                transaction.on_commit(outbox.drain_shard, using=using)
            return run

        if run.mirror_status == SeerRunMirrorStatus.FAILED:
            run.update(mirror_status=SeerRunMirrorStatus.PENDING)
        outbox.payload = _sanitize_json_strings(request.dict())
        outbox.save()
        return run


def create_conversation(
    *,
    organization: Organization,
    user_id: int | None,
    agent: str,
    body: dict[str, Any],
    query: dict[str, str],
    idempotency_key: str,
) -> ConversationResponse:
    unavailable = ConversationResponse(503, {"detail": "Failed to create a Sentry run."})
    viewer = get_viewer_context()
    if (
        viewer is None
        or viewer.organization_id not in (None, organization.id)
        or user_id is None
        or viewer.actor.user_id != user_id
    ):
        logger.warning("seer.agent_conversations.invalid_viewer", extra={"agent": agent})
        return unavailable

    viewer = replace(viewer, organization_id=organization.id)
    request = ConversationCreate(
        agent=agent,
        body=body,
        query=query,
        idempotency_key=idempotency_key,
        viewer_context=viewer.serialize(),
    )
    result = _InlineResult()
    token = _inline_result.set(result)
    try:
        run = reserve_conversation_run(request)
    except (OutboxFlushError, OutboxDatabaseError):
        # The reservation committed. Leave the row pending for the outbox runner.
        logger.warning("seer.agent_conversations.drain_failed", extra={"run_id": result.run_id})
        return result.response or unavailable
    finally:
        _inline_result.reset(token)

    if result.response is not None:
        return result.response

    # A worker or another caller may have drained this shard before we did.
    # A same-key POST recovers Seer's original first message without queuing it again.
    if run.conversation_id is None:
        try:
            run.refresh_from_db()
        except SeerRun.DoesNotExist:
            return unavailable
    if run.conversation_id is None or run.mirror_status != SeerRunMirrorStatus.LIVE:
        return unavailable
    replay = _send_create(run, request, viewer)
    if replay.status >= 400 or replay.conversation_id == run.conversation_id:
        return replay
    logger.warning("seer.agent_conversations.replay_mismatch", extra={"run_id": run.id})
    return unavailable


def finish_conversation_run(run: SeerRun, conversation_id: str | None) -> None:
    # A late error from a concurrent request must never overwrite a successful create.
    if run.conversation_id is not None:
        return
    pending = SeerRun.objects.filter(
        organization_id=run.organization_id,
        id=run.id,
        mirror_status=SeerRunMirrorStatus.PENDING,
        conversation_id__isnull=True,
    )
    if conversation_id is not None:
        try:
            with transaction.atomic(using=router.db_for_write(SeerRun)):
                pending.update(
                    conversation_id=conversation_id, mirror_status=SeerRunMirrorStatus.LIVE
                )
            return
        except IntegrityError as exc:
            if not (
                isinstance(exc.__cause__, UniqueViolation)
                and exc.__cause__.diag.constraint_name == "seer_unique_org_conversation"
            ):
                raise
            logger.warning("seer.agent_conversations.link_conflict", extra={"run_id": run.id})
    pending.update(mirror_status=SeerRunMirrorStatus.FAILED)
