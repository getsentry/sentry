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
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    finish_investigation_announcement,
)
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils.locking import UnableToAcquireLock

logger = logging.getLogger(__name__)

REPORT_READY_NODE = "notebook/metadata"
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


def _is_report_ready(event: WorkflowRunEvent) -> bool:
    return (
        event.kind == WorkflowRunEvent.Kind.NODE_STATUS_CHANGED
        and event.payload.get("node_id") == REPORT_READY_NODE
        and event.payload.get("status") == "succeeded"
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
    if any(_is_report_ready(event) for event in events) and _has_supported_primary_hypothesis(
        run_id
    ):
        announce_workflow_report.delay(run_id)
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
    try:
        run = WorkflowRun.objects.select_related("organization").get(id=run_id)
    except WorkflowRun.DoesNotExist:
        return
    organization = run.organization
    if not features.has("organizations:investigations-first-class-slack", organization):
        return
    channel_id = organization.get_option("sentry:first_class_slack_seer_channel")
    if not channel_id:
        return
    try:
        link = NotebookWorkflowRun.objects.select_related("notebook").get(
            organization_id=organization.id, run_id=run.uuid
        )
    except NotebookWorkflowRun.DoesNotExist:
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
        investigation=link.notebook,
        workflow_run_id=str(run.uuid),
        integration_id=min(integration.id for integration in integrations),
        channel_id=channel_id,
    )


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
