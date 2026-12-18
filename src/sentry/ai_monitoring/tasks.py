import contextlib
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from django.conf import settings
from django.db.models import F, Q, QuerySet
from taskbroker_client.retry import Retry

from sentry.ai_monitoring.conversation_titles import (
    clamp_conversation_id_for_storage,
    clamp_user_message,
    conversation_id_from_span,
    conversation_id_hash,
    first_user_message_from_span,
    generate_conversation_title,
)
from sentry.ai_monitoring.deprecated_models import (
    MAX_REPORTED_MODEL_ROWS,
    group_usages,
    query_reported_models,
    send_deprecated_model_occurrence,
)
from sentry.ai_monitoring.grouptype import DeprecatedAIModelGroupType
from sentry.ai_monitoring.model_deprecations import get_deprecations, refresh_deprecations
from sentry.ai_monitoring.models import AIConversationMetadata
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

logger = logging.getLogger(__name__)

CONVERSATION_TITLE_ROLLOUT_RATE_OPTION = "ai-monitoring.conversation-title-generation.rollout-rate"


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


def _agent_projects() -> QuerySet[Project]:
    return Project.objects.filter(
        status=ObjectStatus.ACTIVE,
        flags=F("flags").bitor(Project.flags.has_insights_agent_monitoring),
    )


class NoDeprecationsError(Exception):
    """
    There's no deprecated models list to detect with: LiteLLM's list hasn't been fetched
    or stored for longer than the cache keeps the last good copy.
    """


@instrumented_task(
    name="sentry.ai_monitoring.tasks.refresh_deprecated_ai_models",
    namespace=ai_agent_monitoring_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def refresh_deprecated_ai_models() -> None:
    """
    Refresh LiteLLM's deprecated models list once a day. On failure, detection uses the
    last good copy.

    Raises `NoDeprecationsError` when there's no list, since detection is then off for
    every organization.
    """
    # Air-gapped installs can't fetch the list.
    if settings.SENTRY_AIR_GAP:
        return

    today = datetime.now(UTC).date()
    try:
        count = refresh_deprecations(today)
    except Exception:
        logger.exception("ai_model_deprecations.fetch_failed")
        result = "error"
    else:
        if not count:
            logger.warning("ai_model_deprecations.empty_list")
        result = "success" if count else "empty"
    metrics.incr("ai_model_deprecations.fetch", tags={"result": result}, sample_rate=1.0)

    if get_deprecations(today) is None:
        raise NoDeprecationsError("No deprecated models list to detect with")


@instrumented_task(
    name="sentry.ai_monitoring.tasks.schedule_deprecated_ai_model_detection",
    namespace=ai_agent_monitoring_tasks,
    expires=60,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def schedule_deprecated_ai_model_detection() -> None:
    """
    Dispatch the next batch of organizations with a project that sends agent spans,
    so each is checked once a day, spread over the day.
    """
    # No list, or no model shuts down within the horizon.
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
    """
    Create an issue for each deprecated model the organization's agent spans called in
    the lookback window. The user resolves the issue once they've moved off the model.
    """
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

    rows = query_reported_models(organization, projects, now)
    usages = group_usages(rows, {project.id: project for project in projects}, deprecations)
    for usage in usages:
        send_deprecated_model_occurrence(usage, now)
    metrics.incr("ai_model_deprecations.issues.sent", amount=len(usages), sample_rate=1.0)

    if len(rows) >= MAX_REPORTED_MODEL_ROWS:
        logger.warning(
            "ai_model_deprecations.detection.too_many_models",
            extra={"organization_id": organization.id},
        )
