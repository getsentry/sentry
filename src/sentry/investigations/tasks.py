import logging
from uuid import UUID

from django.db import router, transaction
from django.utils import timezone
from taskbroker_client.retry import Retry

from sentry import features
from sentry.constants import ObjectStatus
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.notifications.platform.templates.seer import SeerInvestigationNextStep
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    finish_investigation_announcement,
    reply_with_next_steps,
    update_investigation_work_object,
)
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils.locking import UnableToAcquireLock

logger = logging.getLogger(__name__)

REPORT_READY_NODE = "notebook/metadata"
NEXT_STEPS_NODE = "notebook/next_steps"
HYPOTHESIS_KEY_PREFIX = "hypothesis-"


def enqueue_workflow_run_events(run_id: int) -> None:
    try:
        handle_workflow_run_events.delay(run_id)
    except Exception:
        logger.exception("investigations.workflow_events.enqueue_failed", extra={"run_id": run_id})


def enqueue_workflow_run_finished(run_id: int) -> None:
    try:
        finish_workflow_report.delay(run_id)
    except Exception:
        logger.exception(
            "investigations.workflow_finished.enqueue_failed", extra={"run_id": run_id}
        )


def _has_supported_primary_hypothesis(run_id: int) -> bool:
    outputs = WorkflowNodeRun.objects.filter(
        run_id=run_id, checkpoint__node_id=REPORT_READY_NODE
    ).values_list("checkpoint__state__output", flat=True)[:1]
    metadata = next(iter(outputs), None)
    key = (metadata or {}).get("primaryHypothesisKey")
    if not isinstance(key, str) or not key.startswith(HYPOTHESIS_KEY_PREFIX):
        return False
    try:
        judgment_id = UUID(key.removeprefix(HYPOTHESIS_KEY_PREFIX))
    except ValueError:
        return False
    return WorkflowNodeRun.objects.filter(
        run_id=run_id,
        uuid=judgment_id,
        checkpoint__state__output_schema="HypothesisJudgmentArtifact",
        checkpoint__state__output__verdict="supported",
    ).exists()


def _get_next_steps(run_id: int) -> list[SeerInvestigationNextStep]:
    outputs = WorkflowNodeRun.objects.filter(
        run_id=run_id, checkpoint__node_id=NEXT_STEPS_NODE, checkpoint__status="succeeded"
    ).values_list("checkpoint__state__output", flat=True)[:1]
    suggestions = (next(iter(outputs), None) or {}).get("suggestions") or []
    return [
        SeerInvestigationNextStep(title=item["title"], rationale=item["rationale"])
        for item in suggestions
        if isinstance(item, dict) and item.get("title") and item.get("rationale")
    ]


def _get_succeeded_nodes(events: list[WorkflowRunEvent]) -> set[str]:
    return {
        event.payload.get("node_id")
        for event in events
        if event.kind == WorkflowRunEvent.Kind.NODE_STATUS_CHANGED
        and event.payload.get("status") == "succeeded"
    }


def _get_investigation(run_id: int) -> tuple[WorkflowRun, Notebook] | None:
    run = WorkflowRun.objects.select_related("organization").get_or_none(id=run_id)
    if run is None or not features.has(
        "organizations:investigations-first-class-slack", run.organization
    ):
        return None
    link = NotebookWorkflowRun.objects.select_related("notebook").get_or_none(
        organization_id=run.organization_id, run_id=run.uuid
    )
    return (run, link.notebook) if link else None


@instrumented_task(
    name="sentry.investigations.tasks.handle_workflow_run_events",
    namespace=seer_tasks,
)
def handle_workflow_run_events(run_id: int) -> None:
    with transaction.atomic(using=router.db_for_write(WorkflowRunEvent)):
        events = list(
            WorkflowRunEvent.objects.select_for_update(skip_locked=True).filter(
                run_id=run_id, handled_at__isnull=True
            )
        )
        if not events:
            return
        WorkflowRunEvent.objects.filter(id__in=[event.id for event in events]).update(
            handled_at=timezone.now()
        )
    succeeded = _get_succeeded_nodes(events)
    if REPORT_READY_NODE in succeeded and _has_supported_primary_hypothesis(run_id):
        announce_workflow_report.delay(run_id)
    if NEXT_STEPS_NODE in succeeded:
        reply_with_workflow_next_steps.delay(run_id)
    update_workflow_work_objects.delay(run_id=run_id)
    if WorkflowRun.objects.filter(
        id=run_id, checkpoint__status__in=WorkflowRun.FINISHED_STATUSES
    ).exists():
        finish_workflow_report.delay(run_id)


@instrumented_task(
    name="sentry.investigations.tasks.announce_workflow_report",
    namespace=seer_tasks,
    at_most_once=True,
)
def announce_workflow_report(run_id: int) -> None:
    found = _get_investigation(run_id)
    if found is None:
        return
    run, investigation = found
    organization = run.organization
    channel_id = organization.get_option("sentry:first_class_slack_seer_channel")
    if not channel_id:
        return
    integrations = integration_service.get_integrations(
        organization_id=organization.id,
        providers=[IntegrationProviderSlug.SLACK_STAGING.value],
        status=ObjectStatus.ACTIVE,
        org_integration_status=ObjectStatus.ACTIVE,
    )
    if not integrations:
        logger.info(
            "investigations.workflow_report.no_slack_integration",
            extra={"run_id": run_id, "organization_id": organization.id},
        )
        return
    announce_investigation(
        investigation=investigation,
        workflow_run_id=str(run.uuid),
        integration_id=min(integration.id for integration in integrations),
        channel_id=channel_id,
    )
    # The next steps can finish first, with no thread to reply in yet.
    reply_with_workflow_next_steps.delay(run_id)


@instrumented_task(
    name="sentry.investigations.tasks.reply_with_workflow_next_steps",
    namespace=seer_tasks,
    at_most_once=True,
)
def reply_with_workflow_next_steps(run_id: int) -> None:
    found = _get_investigation(run_id)
    if found is None:
        return
    run, investigation = found
    if next_steps := _get_next_steps(run_id):
        reply_with_next_steps(
            investigation=investigation, workflow_run_id=str(run.uuid), next_steps=next_steps
        )


@instrumented_task(
    name="sentry.investigations.tasks.update_workflow_work_objects",
    namespace=seer_tasks,
)
def update_workflow_work_objects(run_id: int) -> None:
    """
    Refreshes the Work Object on each Slack announcement of the run's investigation.

    This edits every announcement on each batch of run events, even ones that don't change the
    card. chat.update is rate limited to Tier 3 (50+ per minute, per app and workspace), so busy
    investigations with many announcements may need these debounced.
    See https://docs.slack.dev/reference/methods/chat.update
    and https://docs.slack.dev/apis/web-api/rate-limits
    """
    run = WorkflowRun.objects.get_or_none(id=run_id)
    if run is None:
        return
    link = NotebookWorkflowRun.objects.select_related("notebook__organization").get_or_none(
        organization_id=run.organization_id, run_id=run.uuid
    )
    if link is None:
        return
    update_investigation_work_object(investigation=link.notebook)


@instrumented_task(
    name="sentry.investigations.tasks.finish_workflow_report",
    namespace=seer_tasks,
    retry=Retry(on=(UnableToAcquireLock,), times=3, delay=5),
)
def finish_workflow_report(run_id: int) -> None:
    try:
        run = WorkflowRun.objects.get(id=run_id)
    except WorkflowRun.DoesNotExist:
        return
    try:
        link = NotebookWorkflowRun.objects.get(organization_id=run.organization_id, run_id=run.uuid)
    except NotebookWorkflowRun.DoesNotExist:
        return
    finish_investigation_announcement(
        investigation_id=link.notebook_id,
        organization_id=run.organization_id,
        workflow_run_id=str(run.uuid),
    )
