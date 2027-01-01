import contextlib
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import sentry_sdk
from django.conf import settings
from django.db.models import F, Q, QuerySet
from django.utils import timezone
from taskbroker_client.retry import Retry

from sentry.ai_monitoring.conversation_titles import (
    clamp_conversation_id_for_storage,
    clamp_user_message,
    conversation_id_from_span,
    conversation_id_hash,
    custom_title_from_span,
    first_user_message_from_span,
    generate_conversation_title,
)
from sentry.ai_monitoring.grouptype import DeprecatedAIModelGroupType
from sentry.ai_monitoring.model_deprecation_detection import (
    MAX_MODEL_CALL_ROWS,
    find_ai_model_calls,
    find_deprecated_model_usages,
    keep_usages_after_resolution,
    send_deprecated_model_occurrence,
)
from sentry.ai_monitoring.model_deprecations import get_deprecations, refresh_deprecations
from sentry.ai_monitoring.models import AIConversationMetadata, ConversationTitleSource
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.project import Project
from sentry.options.rollout import in_rollout_group
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import ai_agent_monitoring_tasks
from sentry.utils import metrics
from sentry.utils.cursored_scheduler import CursoredScheduler
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)

CONVERSATION_TITLE_ROLLOUT_RATE_OPTION = "ai-monitoring.conversation-title-generation.rollout-rate"

logger = logging.getLogger(__name__)


def _can_store_generated(source_ts: datetime) -> Q:
    """Rows a generated title may overwrite: untitled, or generated from a later span."""
    return Q(title_source=ConversationTitleSource.GENERATED) & (
        Q(title_source_timestamp__isnull=True) | Q(title_source_timestamp__gt=source_ts)
    )


def _can_store_custom(source_ts: datetime) -> Q:
    """Rows a custom title may overwrite: generated, or custom from an earlier-or-equal span."""
    return Q(title_source=ConversationTitleSource.GENERATED) | Q(
        title_source_timestamp__lte=source_ts
    )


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
        if existing.title_source == ConversationTitleSource.CUSTOM:
            metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "custom_title"})
            return
    if (
        existing is not None
        and existing.title_source_timestamp is not None
        and source_ts >= existing.title_source_timestamp
    ):
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "later_or_equal_ts"})
        return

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
    elif qs.filter(_can_store_generated(source_ts)).update(
        title=title, title_source_timestamp=source_ts
    ):
        metrics.incr("ai_monitoring.conversation_title.written", tags={"result": "updated"})
    else:
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "lost_create_race"})


@instrumented_task(
    name="sentry.ai_monitoring.tasks.store_custom_ai_conversation_title",
    namespace=ai_agent_monitoring_tasks,
    silo_mode=SiloMode.CELL,
    retry=Retry(times=3, delay=5, on=(Exception,)),
)
def store_custom_ai_conversation_title(
    project_id: int, conversation_id: str, title: str, source_timestamp: float
) -> None:
    """Persist a title set by the application (latest span wins, over any generated title)."""
    try:
        Project.objects.get_from_cache(id=project_id)
    except Project.DoesNotExist:
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "project_not_found"})
        return

    source_ts = datetime.fromtimestamp(source_timestamp, tz=UTC)
    title_fields = {
        "title": title,
        "title_source": ConversationTitleSource.CUSTOM,
        "title_source_timestamp": source_ts,
    }
    metadata, created = AIConversationMetadata.objects.get_or_create(
        project_id=project_id,
        conversation_id_hash=conversation_id_hash(conversation_id),
        defaults={
            "conversation_id": clamp_conversation_id_for_storage(conversation_id),
            **title_fields,
        },
    )
    writable = AIConversationMetadata.objects.filter(_can_store_custom(source_ts), id=metadata.id)
    # `update` doesn't bump `date_updated`, which retention goes by.
    if created or writable.update(**title_fields, date_updated=timezone.now()):
        metrics.incr("ai_monitoring.conversation_title.written", tags={"result": "custom"})
    else:
        metrics.incr("ai_monitoring.conversation_title.skip", tags={"reason": "older_custom_title"})


def spawn_conversation_title_generation(
    spans: Sequence[Mapping[str, Any]], project: Project
) -> None:
    """Spawn one title task per conversation.

    Stores the title the application set (latest span wins), or else generates one
    (earliest user message wins).
    """
    # Storing a custom title involves no AI, so it also happens when AI features are hidden.
    can_generate = not project.organization.get_option("sentry:hide_ai_features")

    custom_by_conversation: dict[str, tuple[float, str]] = {}
    earliest_by_conversation: dict[str, tuple[float, str]] = {}

    for span in spans:
        conversation_id = conversation_id_from_span(span)
        if conversation_id is None:
            continue

        source_timestamp = span["start_timestamp"]

        custom_title = custom_title_from_span(span)
        if custom_title is not None:
            custom = custom_by_conversation.get(conversation_id)
            if custom is None or source_timestamp >= custom[0]:
                custom_by_conversation[conversation_id] = (source_timestamp, custom_title)
            earliest_by_conversation.pop(conversation_id, None)

        if not can_generate or conversation_id in custom_by_conversation:
            continue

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
        for conversation_id, (source_timestamp, title) in custom_by_conversation.items():
            store_custom_ai_conversation_title.delay(
                project_id=project.id,
                conversation_id=conversation_id,
                title=title,
                source_timestamp=source_timestamp,
            )

        for conversation_id, (source_timestamp, message) in earliest_by_conversation.items():
            generate_ai_conversation_title.delay(
                project_id=project.id,
                conversation_id=conversation_id,
                first_user_message=clamp_user_message(message),
                source_timestamp=source_timestamp,
            )
            metrics.incr("ai_monitoring.conversation_title.enqueued")


def _agent_projects() -> QuerySet[Project]:
    return Project.objects.filter(
        status=ObjectStatus.ACTIVE,
        flags=F("flags").bitor(Project.flags.has_insights_agent_monitoring),
    )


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


@instrumented_task(
    name="sentry.ai_monitoring.tasks.schedule_deprecated_ai_model_detection",
    namespace=ai_agent_monitoring_tasks,
    expires=60,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def schedule_deprecated_ai_model_detection() -> None:
    if not get_deprecations(datetime.now(UTC).date()):
        return

    CursoredScheduler(
        name="deprecated_ai_model_detection",
        schedule_key="deprecated-ai-model-detection-schedule",
        queryset=Organization.objects.filter(
            status=OrganizationStatus.ACTIVE,
            id__in=_agent_projects().values("organization_id"),
        ),
        task=detect_deprecated_ai_models_for_organization,
        cycle_duration=timedelta(days=1),
    ).tick()


@instrumented_task(
    name="sentry.ai_monitoring.tasks.detect_deprecated_ai_models_for_organization",
    namespace=ai_agent_monitoring_tasks,
    processing_deadline_duration=120,
    silo_mode=SiloMode.CELL,
)
def detect_deprecated_ai_models_for_organization(organization_id: int) -> None:
    try:
        organization = Organization.objects.get_from_cache(id=organization_id)
    except Organization.DoesNotExist:
        return
    if organization.status != OrganizationStatus.ACTIVE:
        return
    if not DeprecatedAIModelGroupType.allow_ingest(organization):
        return

    now = datetime.now(UTC)
    deprecations = get_deprecations(now.date())
    if not deprecations:
        return

    projects = list(_agent_projects().filter(organization_id=organization.id))
    if not projects:
        return

    rows = find_ai_model_calls(projects, now)
    usages = find_deprecated_model_usages(rows, projects, deprecations)
    usages = keep_usages_after_resolution(usages, now)
    for usage in usages:
        send_deprecated_model_occurrence(usage, now)
    if usages:
        logger.info(
            "ai_model_deprecations.detection",
            extra={"organization_id": organization.id, "occurrences": len(usages)},
        )

    if len(rows) >= MAX_MODEL_CALL_ROWS:
        logger.warning(
            "ai_model_deprecations.detection.too_many_models",
            extra={"organization_id": organization.id},
        )
