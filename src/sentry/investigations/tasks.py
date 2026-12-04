import logging

from django.db import router, transaction
from django.utils import timezone

from sentry import features
from sentry.constants import ObjectStatus
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.notebooks.models import NotebookWorkflowRun
from sentry.seer.entrypoints.slack.investigation import announce_investigation
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks

logger = logging.getLogger(__name__)

# The alert goes out once the hypotheses are judged, then gets the summary when the report is ready.
ANNOUNCE_NODES = ("judge", "notebook/metadata")


def enqueue_workflow_run_events(run_id: int) -> None:
    try:
        handle_workflow_run_events.delay(run_id)
    except Exception:
        logger.exception("investigations.workflow_events.enqueue_failed", extra={"run_id": run_id})


def _is_announce_event(event: WorkflowRunEvent) -> bool:
    return (
        event.kind == WorkflowRunEvent.Kind.NODE_STATUS_CHANGED
        and event.payload.get("node_id") in ANNOUNCE_NODES
        and event.payload.get("status") == "succeeded"
    )


def _has_supported_hypothesis(run_id: int) -> bool:
    return WorkflowNodeRun.objects.filter(
        run_id=run_id,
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
    if any(_is_announce_event(event) for event in events) and _has_supported_hypothesis(run_id):
        announce_workflow_run.delay(run_id)


@instrumented_task(
    name="sentry.investigations.tasks.announce_workflow_run",
    namespace=seer_tasks,
    at_most_once=True,
)
def announce_workflow_run(run_id: int) -> None:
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
            "investigations.workflow_announce.no_slack_integration",
            extra={"run_id": run_id, "organization_id": organization.id},
        )
        return
    announce_investigation(
        investigation=link.notebook,
        workflow_run_id=str(run.uuid),
        integration_id=min(integration.id for integration in integrations),
        channel_id=channel_id,
    )
