import logging
from typing import Any
from uuid import UUID

from django.db import OperationalError, router, transaction
from django.utils import timezone
from pydantic import ValidationError
from taskbroker_client.retry import Retry

from sentry import features
from sentry.anomaly_detection.contracts import ChangeType, SeriesKey
from sentry.anomaly_detection.recovery import has_slowdown_recovered
from sentry.constants import ObjectStatus
from sentry.hybridcloud.rpc.service import RpcRemoteException
from sentry.inbox.notebook import NOTEBOOK_PARTICIPANT_ADDED, NotebookParticipantAddedData
from sentry.inbox.types import SYSTEM_ACTOR
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.investigations.services.anomaly import workflow_anomaly
from sentry.investigations.services.workflow_report import get_participants
from sentry.investigations.types import (
    BROAD_SCAN_NODE,
    JUDGE_NODE,
    NEXT_STEPS_NODE,
    PARTICIPANTS_NODE,
    QUERY_SUMMARY_NODE,
    REPORT_READY_NODE,
    SKEPTIC_NODE,
    SkepticResult,
)
from sentry.notebooks.models import Notebook, NotebookStatus, NotebookWorkflowRun
from sentry.notebooks.services import NotebookValidationError
from sentry.notifications.platform.inbox import create_inbox_items
from sentry.notifications.platform.templates.seer import SeerInvestigationNextStep
from sentry.seer.entrypoints.slack.investigation import (
    announce_investigation,
    has_written_metadata,
    reply_with_next_steps,
    update_investigation_work_object,
)
from sentry.seer.entrypoints.slack.investigation_alert import (
    get_alert_lines,
    post_investigation_alert,
    send_alert_replies,
)
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.users.services.user.service import user_service

logger = logging.getLogger(__name__)

HYPOTHESIS_KEY_PREFIX = "hypothesis-"
# The input type of the investigations anomaly detection starts.
ANOMALY_INPUT_TYPE = "anomaly"


def enqueue_workflow_run_events(run_id: int) -> None:
    try:
        handle_workflow_run_events.delay(run_id)
    except Exception:
        logger.exception("investigations.workflow_events.enqueue_failed", extra={"run_id": run_id})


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


def _verification_suppresses_alert(run_id: int) -> bool:
    """
    Whether anomaly verification found the anomaly not worth an alert.
    The investigation still runs to the end, but it isn't announced.
    """
    outputs = WorkflowNodeRun.objects.filter(
        run_id=run_id, checkpoint__node_id=SKEPTIC_NODE, checkpoint__status="succeeded"
    ).values_list("checkpoint__state__output", flat=True)
    return any(_is_not_worth_an_alert(run_id, output) for output in outputs)


def _is_not_worth_an_alert(run_id: int, output: Any) -> bool:
    if not isinstance(output, dict):
        return False
    if output.get("final_signal_verdict") is None:
        # Backwards compatible: Seer saved this result before it had a signal verdict and dimensions.
        return output.get("final_verdict") == "noise"
    try:
        result = SkepticResult.parse_obj(output)
    except ValidationError as e:
        logger.exception(
            "investigations.skeptic_result.invalid",
            extra={"run_id": run_id, "errors": e.errors()},
        )
        # Alert on a result we can't read.
        return False
    dimensions = result.final_dimensions
    if result.final_signal_verdict == "noise":
        return True
    if dimensions.outcome_of_failing_work == "done_by_retry_or_fallback":
        return True
    single_source = dimensions.anomaly_sources == "single"
    background_task = dimensions.estimated_product_importance == "background"
    existing_failure = dimensions.failure_history == "existing"
    if single_source and (background_task or existing_failure):
        return True
    return (
        dimensions.outcome_of_failing_work == "done_slower"
        and dimensions.failure_rate_per_request == "flat_or_lower"
        and (
            dimensions.anomaly_magnitude in ("marginally_outside", "within", "too_few_events")
            or (dimensions.recovery_status == "back_within" and background_task)
            # The skeptic read recovery_status minutes ago, so check again before alerting.
            or _slowdown_has_recovered(run_id)
        )
    )


def _slowdown_has_recovered(run_id: int) -> bool:
    """Whether the detector sees the run's slowdown as over now. False when it can't tell."""
    run = WorkflowRun.objects.get(id=run_id)
    try:
        anomaly = workflow_anomaly(run.checkpoint["input"])
    except NotebookValidationError:
        # Alert on an anomaly we can't read. workflow_anomaly logs it.
        return False
    if (
        anomaly is None
        or anomaly.evidence.change_type != ChangeType.SLOWDOWN
        or len(anomaly.project_ids) != 1
    ):
        return False
    key = SeriesKey(
        anomaly.project_ids[0],
        anomaly.environment,
        anomaly.evidence.signal,
        anomaly.evidence.metric,
        anomaly.evidence.dimension_value or "",
    )
    recovered = has_slowdown_recovered(run.organization_id, key)
    if recovered:
        logger.info(
            "investigations.investigation_alert.slowdown_recovered",
            extra={"run_id": run_id, "organization_id": run.organization_id},
        )
    return recovered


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


def _get_judged_alert(run_id: int) -> tuple[str, str] | None:
    """
    The alert's headline and summary once the hypotheses are judged, before the notebook is
    written: the most confident supported hypothesis and the broad scan's summary. None when
    nothing was supported.
    """
    judgments = WorkflowNodeRun.objects.filter(
        run_id=run_id,
        checkpoint__status="succeeded",
        checkpoint__state__output_schema="HypothesisJudgmentArtifact",
        checkpoint__state__output__verdict="supported",
    ).values_list(
        "checkpoint__state__output__confidence", "checkpoint__state__input__hypothesis__statement"
    )
    supported = [
        (confidence if isinstance(confidence, (int, float)) else 0, statement)
        for confidence, statement in judgments
        if isinstance(statement, str) and statement
    ]
    summaries = WorkflowNodeRun.objects.filter(
        run_id=run_id, checkpoint__node_id=BROAD_SCAN_NODE, checkpoint__status="succeeded"
    ).values_list("checkpoint__state__output__summary", flat=True)[:1]
    summary = next(iter(summaries), None)
    if not supported or not isinstance(summary, str) or not summary:
        return None
    _, headline = max(supported, key=lambda judgment: judgment[0])
    return headline, summary


def _get_succeeded_nodes(events: list[WorkflowRunEvent]) -> set[str]:
    return {
        event.payload.get("node_id")
        for event in events
        if event.kind == WorkflowRunEvent.Kind.NODE_STATUS_CHANGED
        and event.payload.get("status") == "succeeded"
    }


def _get_alert_channel(run: WorkflowRun) -> str | None:
    """The Slack channel for the run's alert. Only anomaly detection's investigations have one."""
    workflow_input = run.checkpoint.get("input")
    if not isinstance(workflow_input, dict) or workflow_input.get("type") != ANOMALY_INPUT_TYPE:
        return None
    return run.organization.get_option("sentry:first_class_slack_seer_channel")


def enqueue_work_object_update(
    run: WorkflowRun, events: list[WorkflowRunEvent], *, status_changed: bool
) -> None:
    if not status_changed and _get_succeeded_nodes(events).isdisjoint(
        {PARTICIPANTS_NODE, QUERY_SUMMARY_NODE, REPORT_READY_NODE}
    ):
        return
    try:
        if _get_alert_channel(run):
            update_workflow_work_objects.delay(run_id=run.id)
    except Exception:
        logger.exception(
            "investigations.work_object_update.enqueue_failed", extra={"run_id": run.id}
        )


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
    handle_alert_events(run_id=run_id, succeeded=succeeded)


def handle_alert_events(*, run_id: int, succeeded: set[str]) -> None:
    if QUERY_SUMMARY_NODE in succeeded:
        _materialize_query_summary(run_id)
    if JUDGE_NODE in succeeded:
        announce_investigation_alert.delay(run_id)
    if NEXT_STEPS_NODE in succeeded:
        send_investigation_alert_replies.delay(run_id)
    if PARTICIPANTS_NODE in succeeded:
        record_participant_inbox_items.delay(run_id)


def _materialize_query_summary(run_id: int) -> None:
    """Copy the early workflow artifact into the reusable trigger source."""
    run = WorkflowRun.objects.get_or_none(id=run_id)
    if run is None:
        return
    binding = NotebookWorkflowRun.objects.select_related("notebook").get_or_none(
        organization_id=run.organization_id, run_id=run.uuid
    )
    if binding is None:
        return
    node = WorkflowNodeRun.objects.get_or_none(
        run_id=run.id,
        checkpoint__node_id=QUERY_SUMMARY_NODE,
        checkpoint__status="succeeded",
    )
    output = node.checkpoint.get("state", {}).get("output") if node else None
    summary = output.get("summary") if isinstance(output, dict) else None
    highlight = binding.notebook.source.get("highlightQuery")
    # The frontend treats any highlightQuery as a chart, so a summary can't create one.
    if (
        not isinstance(summary, str)
        or not summary
        or not isinstance(highlight, dict)
        or not highlight
    ):
        return
    binding.notebook.update(
        source={**binding.notebook.source, "highlightQuery": {**highlight, "summary": summary}}
    )


@instrumented_task(
    name="sentry.investigations.tasks.announce_investigation_alert",
    namespace=seer_tasks,
    at_most_once=True,
)
def announce_investigation_alert(run_id: int) -> None:
    found = _get_investigation(run_id)
    if (
        # The org doesn't have the flag, or the run has no investigation.
        found is None
        # Only anomaly detection's investigations have a channel.
        or not (channel_id := _get_alert_channel(found[0]))
        or _verification_suppresses_alert(run_id)
        # No supported finding that the judge said is worth an alert.
        or (lines := get_alert_lines(run_id)) is None
    ):
        return
    run, investigation = found
    organization = run.organization
    integrations = integration_service.get_integrations(
        organization_id=organization.id,
        providers=[IntegrationProviderSlug.SLACK_STAGING.value],
        status=ObjectStatus.ACTIVE,
        org_integration_status=ObjectStatus.ACTIVE,
    )
    if not integrations:
        logger.info(
            "investigations.investigation_alert.no_slack_integration",
            extra={"run_id": run_id, "organization_id": organization.id},
        )
        return
    post_investigation_alert(
        investigation=investigation,
        run=run,
        integration_id=min(integration.id for integration in integrations),
        channel_id=channel_id,
        lines=lines,
    )
    send_investigation_alert_replies.delay(run_id)


@instrumented_task(
    name="sentry.investigations.tasks.send_investigation_alert_replies",
    namespace=seer_tasks,
    at_most_once=True,
)
def send_investigation_alert_replies(run_id: int) -> None:
    found = _get_investigation(run_id)
    if found is None:
        return
    run, investigation = found
    send_alert_replies(investigation=investigation, run=run)


# Not called for now: handle_alert_events replaces it while we try the Slack alert. Kept so that
# reverting is calling this from handle_workflow_run_events again.
def handle_card_events(*, run_id: int, succeeded: set[str]) -> None:
    if (
        (JUDGE_NODE in succeeded and _get_judged_alert(run_id))
        or (REPORT_READY_NODE in succeeded and _has_supported_primary_hypothesis(run_id))
    ) and not _verification_suppresses_alert(run_id):
        announce_workflow_report.delay(run_id)
    if NEXT_STEPS_NODE in succeeded:
        reply_with_workflow_next_steps.delay(run_id)
    if PARTICIPANTS_NODE in succeeded:
        record_participant_inbox_items.delay(run_id)
    update_workflow_work_objects.delay(run_id=run_id)


@instrumented_task(
    name="sentry.investigations.tasks.record_participant_inbox_items",
    namespace=seer_tasks,
    retry=Retry(times=3, on=(RpcRemoteException, OperationalError), delay=60),
)
def record_participant_inbox_items(run_id: int) -> None:
    run = WorkflowRun.objects.get_or_none(id=run_id)
    if run is None:
        return
    binding = NotebookWorkflowRun.objects.select_related("notebook__organization").get_or_none(
        organization_id=run.organization_id,
        run_id=run.uuid,
        notebook__status=NotebookStatus.ACTIVE,
    )
    if binding is None:
        return
    emails = [
        email for person in get_participants(run) if (email := person.get("email", "").strip())
    ]
    if not emails:
        return
    users = user_service.get_many_by_email(organization_id=run.organization_id, emails=emails)
    create_inbox_items(
        event_type=NOTEBOOK_PARTICIPANT_ADDED,
        subject=binding.notebook,
        data=NotebookParticipantAddedData(investigation_run_uuid=str(run.uuid)),
        user_ids=[user.id for user in users],
        actor=SYSTEM_ACTOR,
    )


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
    channel_id = _get_alert_channel(run)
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
    judged = None
    if not has_written_metadata(investigation=investigation, workflow_run_id=str(run.uuid)):
        judged = _get_judged_alert(run_id)
    headline, summary = judged or (investigation.title, investigation.summary)
    announce_investigation(
        investigation=investigation,
        headline=headline,
        summary=summary,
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

    Each announcement has its own copy of the card. chat.update is rate limited to Tier 3
    (50+ per minute, per app and workspace).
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
