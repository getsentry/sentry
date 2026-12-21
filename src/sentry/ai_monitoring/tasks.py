import contextlib
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db.models import Q
from taskbroker_client.constants import CompressionType
from taskbroker_client.retry import Retry

from sentry import features
from sentry.ai_monitoring.conversation_titles import (
    clamp_conversation_id_for_storage,
    clamp_user_message,
    conversation_id_from_span,
    conversation_id_hash,
    first_user_message_from_span,
    generate_conversation_title,
)
from sentry.ai_monitoring.default_monitors import (
    AGENT_MONITORS_DELAY,
    PENDING_AGENT_MONITORS_OPTION,
    ensure_default_agent_detectors,
)
from sentry.ai_monitoring.models import AIConversationMetadata
from sentry.constants import ObjectStatus
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import OrganizationStatus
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


def _is_earliest(source_ts: datetime) -> Q:
    """Rows this source is allowed to overwrite: untitled, or titled from a later span."""
    return Q(title_source_timestamp__isnull=True) | Q(title_source_timestamp__gt=source_ts)


@instrumented_task(
    name="sentry.ai_monitoring.tasks.generate_ai_conversation_title",
    namespace=ai_agent_monitoring_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=40,
    compression_type=CompressionType.ZSTD,  # first_user_message can be up to ~8KB of text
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


def _ready_for_agent_monitors(pending: Sequence[ProjectOption]) -> list[int]:
    """The ids of the options that are old enough, in orgs that have the feature."""
    cutoff = time.time() - AGENT_MONITORS_DELAY.total_seconds()
    old_enough = [option for option in pending if option.value <= cutoff]
    organizations = {
        option.project.organization_id: option.project.organization for option in old_enough
    }
    enabled = features.batch_has_for_organizations(
        "organizations:default-agent-monitors", list(organizations.values())
    )
    if enabled is None:
        # Fail the tick, so the next one tries again instead of waiting for the next cycle.
        raise RuntimeError("Failed to check organizations:default-agent-monitors")
    return [
        option.id
        for option in old_enough
        if enabled.get(f"organization:{option.project.organization_id}")
    ]


@instrumented_task(
    name="sentry.ai_monitoring.tasks.schedule_default_agent_monitors",
    namespace=ai_agent_monitoring_tasks,
    silo_mode=SiloMode.CELL,
)
def schedule_default_agent_monitors() -> None:
    """Once a day, create monitors for each project whose first agent span is old enough."""
    CursoredScheduler(
        name="default_agent_monitors",
        schedule_key="default-agent-monitors",
        queryset=ProjectOption.objects.filter(
            key=PENDING_AGENT_MONITORS_OPTION,
            project__status=ObjectStatus.ACTIVE,
            project__organization__status=OrganizationStatus.ACTIVE,
        ).select_related("project__organization"),
        task=create_default_agent_monitors,
        cycle_duration=timedelta(days=1),
        prevalidate_batch=_ready_for_agent_monitors,
    ).tick()


@instrumented_task(
    name="sentry.ai_monitoring.tasks.create_default_agent_monitors",
    namespace=ai_agent_monitoring_tasks,
    silo_mode=SiloMode.CELL,
    # Three monitors, each up to SENTRY_SNUBA_TIMEOUT (30s) of Snuba and
    # 4 x SEER_ANOMALY_DETECTION_TIMEOUT (5s) of Seer: about 150s, plus margin.
    processing_deadline_duration=180,
    retry=Retry(times=3, delay=5, on=(Exception,)),
)
def create_default_agent_monitors(pending_option_id: int) -> None:
    try:
        option = ProjectOption.objects.select_related("project__organization").get(
            id=pending_option_id, key=PENDING_AGENT_MONITORS_OPTION
        )
    except ProjectOption.DoesNotExist:
        return
    project = option.project
    # The scheduler checked these up to a day ago.
    if project.status != ObjectStatus.ACTIVE or not features.has(
        "organizations:default-agent-monitors", project.organization
    ):
        return

    # If this raises, the option stays and the scheduler tries again the next day.
    ensure_default_agent_detectors(project)
    project.delete_option(PENDING_AGENT_MONITORS_OPTION)
