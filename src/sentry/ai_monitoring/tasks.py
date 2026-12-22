import contextlib
import hashlib
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import sentry_sdk
from django.conf import settings
from django.db.models import Q
from redis.exceptions import RedisError
from taskbroker_client.retry import Retry

from sentry.ai_monitoring.conversation_titles import (
    clamp_conversation_id_for_storage,
    clamp_user_message,
    conversation_id_from_span,
    conversation_id_hash,
    first_user_message_from_span,
    generate_conversation_title,
)
from sentry.ai_monitoring.model_deprecations import refresh_deprecations
from sentry.ai_monitoring.models import AIConversationMetadata
from sentry.models.project import Project
from sentry.options.rollout import in_rollout_group
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import ai_agent_monitoring_tasks
from sentry.utils import metrics
from sentry.utils.redis import redis_clusters
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)

CONVERSATION_TITLE_ROLLOUT_RATE_OPTION = "ai-monitoring.conversation-title-generation.rollout-rate"
FIRST_MESSAGE_REPEAT_WINDOW_SECONDS = 24 * 60 * 60

logger = logging.getLogger(__name__)


def _record_first_message_repeat(organization_id: int, first_user_message: str) -> None:
    """Count how often an org's first user message repeats, to size a title cache keyed on it."""
    digest = hashlib.sha256(first_user_message.encode()).hexdigest()
    key = f"ai-monitoring:conversation-title:first-message:{organization_id}:{digest}"
    try:
        is_new = redis_clusters.get("default").set(
            key, 1, ex=FIRST_MESSAGE_REPEAT_WINDOW_SECONDS, nx=True
        )
    except RedisError:
        # A failure here must not fail the task, because a retry would call Seer again.
        logger.warning(
            "ai_monitoring.conversation_title.repeat_check_failed",
            extra={"organization_id": organization_id},
            exc_info=True,
        )
        return
    metrics.incr(
        "ai_monitoring.conversation_title.first_message",
        tags={"repeat": "false" if is_new else "true"},
    )


def _is_earliest(source_ts: datetime) -> Q:
    """Rows this source is allowed to overwrite: untitled, or titled from a later span."""
    return Q(title_source_timestamp__isnull=True) | Q(title_source_timestamp__gt=source_ts)


@instrumented_task(
    name="sentry.ai_monitoring.tasks.generate_ai_conversation_title",
    namespace=ai_agent_monitoring_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=40,
    retry=Retry(times=3, delay=5, on=(Exception,)),
)
def generate_ai_conversation_title(
    project_id: int,
    conversation_id: str,
    first_user_message: str,
    source_timestamp: float,
) -> None:
    """Generate and persist the title for a single gen_ai conversation (earliest span wins)."""
    source_ts = datetime.fromtimestamp(source_timestamp, tz=UTC)

    try:
        project = Project.objects.get_from_cache(id=project_id)
    except Project.DoesNotExist:
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "project_not_found"})
        return

    organization = project.organization
    if organization.get_option("sentry:hide_ai_features"):
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "hide_ai_features"})
        return
    if not in_rollout_group(CONVERSATION_TITLE_ROLLOUT_RATE_OPTION, conversation_id):
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "not_in_rollout"})
        return

    conv_hash = conversation_id_hash(conversation_id)
    qs = AIConversationMetadata.objects.filter(
        project_id=project_id,
        conversation_id_hash=conv_hash,
    )

    # Skip Seer if we already have a title from an earlier-or-equal span.
    existing = qs.first()
    if existing is not None:
        existing.save(update_fields=["date_updated"])
    if (
        existing is not None
        and existing.title_source_timestamp is not None
        and source_ts >= existing.title_source_timestamp
    ):
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "later_or_equal_ts"})
        return

    _record_first_message_repeat(organization.id, first_user_message)
    title = generate_conversation_title(first_user_message, organization)

    _, created = AIConversationMetadata.objects.get_or_create(
        project_id=project_id,
        conversation_id_hash=conv_hash,
        defaults={
            "conversation_id": clamp_conversation_id_for_storage(conversation_id),
            "title": title,
            "title_source_timestamp": source_ts,
        },
    )
    if created:
        metrics.incr("ai_monitoring.conversation_title.written", tags={"result": "created"})
    elif qs.filter(_is_earliest(source_ts)).update(title=title, title_source_timestamp=source_ts):
        metrics.incr("ai_monitoring.conversation_title.written", tags={"result": "updated"})
    else:
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "lost_create_race"})


def spawn_conversation_title_generation(
    spans: Sequence[Mapping[str, Any]], project: Project
) -> None:
    """Spawn one title-generation task per conversation (earliest user message wins)."""
    organization = project.organization
    if organization.get_option("sentry:hide_ai_features"):
        return

    earliest_by_conversation: dict[str, tuple[float, str]] = {}

    for span in spans:
        conversation_id = conversation_id_from_span(span)
        if conversation_id is None:
            continue

        source_timestamp = span["start_timestamp"]

        # Later/equal spans cannot win; skip costly message extraction.
        current = earliest_by_conversation.get(conversation_id)
        if current is not None and source_timestamp >= current[0]:
            continue

        first_user_message = first_user_message_from_span(span)
        if first_user_message is None:
            continue

        earliest_by_conversation[conversation_id] = (source_timestamp, first_user_message)

    scope: contextlib.AbstractContextManager[None] = contextlib.nullcontext()
    if get_viewer_context() is None:
        scope = viewer_context_scope(
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM),
                organization_id=project.organization_id,
                project_id=project.id,
            )
        )

    with scope:
        for conversation_id, (source_timestamp, message) in earliest_by_conversation.items():
            generate_ai_conversation_title.delay(
                project_id=project.id,
                conversation_id=conversation_id,
                first_user_message=clamp_user_message(message),
                source_timestamp=source_timestamp,
            )
            metrics.incr("ai_monitoring.conversation_title.enqueued")


@instrumented_task(
    name="sentry.ai_monitoring.tasks.fetch_deprecated_ai_models",
    namespace=ai_agent_monitoring_tasks,
    processing_deadline_duration=60,
    retry=Retry(times=4, delay=10 * 60, on=(Exception,)),
    silo_mode=SiloMode.CELL,
)
def fetch_deprecated_ai_models() -> None:
    if settings.SENTRY_AIR_GAP:
        return

    count = refresh_deprecations(datetime.now(UTC).date())
    if not count:
        # Retrying soon rarely helps, and the cached list lasts until tomorrow's fetch.
        sentry_sdk.capture_message("LiteLLM's deprecated models list is empty", level="warning")
        return
    logger.info("ai_model_deprecations.fetch", extra={"result": "success", "count": count})
