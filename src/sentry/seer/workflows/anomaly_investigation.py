"""Start Seer's anomaly verification workflow for an anomaly detection (ADv2) anomaly.

ADv2's detector calls `start_anomaly_investigation` for each anomaly it opens, in place of
`create_detector_investigation`. The anomaly runs through the org's anomaly investigation
automation, which is created the first time one is needed: the automation records the run,
scopes it and owns the service account it runs as. The run hands the anomaly to Seer's
`anomaly_verification_then_full` workflow, which decides quickly whether it is real, alerts,
and then runs the full investigation.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from rest_framework.exceptions import PermissionDenied
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task

from sentry import features
from sentry.anomaly_detection.contracts import Signal
from sentry.anomaly_detection.inputs.measurements import (
    FAILED_REQUESTS,
    REQUESTS,
    SPAN_SLICES,
)
from sentry.constants import ObjectStatus
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.actor_access import resolve_investigation_service_account
from sentry.investigations.services.workflow_client import forward_workflow_request
from sentry.locks import locks
from sentry.models.organization import Organization
from sentry.notebooks.services.notebooks import NotebookValidationError
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowExecutionExtras,
    SeerWorkflowExecutionStatus,
    SeerWorkflowRunSource,
    SeerWorkflowStrategy,
    WorkflowRunError,
)
from sentry.seer.workflows.anomaly import (
    AnomalyInputs,
    AnomalyInvestigationDefinition,
    trigger_key_for,
)
from sentry.seer.workflows.base import (
    AllProjects,
    SeerServiceAccountGrant,
    WorkflowUpdateError,
    lock_config,
)
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.seer_workflow_outputs.executions import link_workflow_run_output
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils import metrics
from sentry.utils.locking import UnableToAcquireLock
from sentry.viewer_context import ViewerContext, viewer_context_scope
from sentry.workflow_engine.models import Detector

logger = logging.getLogger(__name__)

FEATURE = "organizations:seer-anomaly-fast-step"
WORKFLOW_NAME = "anomaly_verification_then_full"
AUTOMATION_NAME = "Anomaly investigations"
# What the automation's investigations can read, as the automations UI grants by default.
AUTOMATION_SCOPES = ("event:read", "member:read", "org:read", "project:read", "team:read")

# Fallback for evidence without ADv2's own `series` query: what each signal measures, as
# (dataset, aggregate, query). Remove once every detector sends `series`.
SIGNAL_QUERIES: Mapping[str, tuple[str, str, str]] = {
    Signal.ERRORS: ("events", "count()", "event.type:error"),
    Signal.ERRORS_BY_RELEASE: ("events", "count()", "event.type:error"),
    Signal.NEW_ISSUE: ("events", "count()", "event.type:error"),
    Signal.ERROR_RATE: ("events", "count()", "event.type:error"),
    Signal.REQUESTS: ("spans", "count()", REQUESTS.query),
    Signal.FAILED_REQUESTS: ("spans", "count()", FAILED_REQUESTS.query),
    # A rate of failed requests; the count of failures is what the investigation can query.
    Signal.FAILED_RATE: ("spans", "count()", FAILED_REQUESTS.query),
    **{signal.name: ("spans", "p95(span.duration)", signal.query) for signal in SPAN_SLICES},
}
_DEFAULT_QUERY = ("events", "count()", "")
_FALLING_CHANGES = frozenset({"drop", "silence"})


class SeerUnavailable(Exception):
    """Seer could not be reached or failed; the task retries."""


class AutomationNotReady(Exception):
    """The automation is being created, or its service account isn't linked yet; the task retries."""


class SkipReason(StrEnum):
    DETECTOR_MISSING = "detector_missing"
    PROJECT_INACTIVE = "project_inactive"
    FEATURE_DISABLED = "feature_disabled"
    AUTOMATION_UNAVAILABLE = "automation_unavailable"
    AUTOMATION_NOT_READY = "automation_not_ready"
    AUTOMATION_DISABLED = "automation_disabled"
    OUT_OF_SCOPE = "out_of_scope"
    QUOTA_EXCEEDED = "quota_exceeded"
    CREATOR_REJECTED = "creator_rejected"
    DUPLICATE = "duplicate"
    REJECTED = "rejected"
    SEER_UNAVAILABLE = "seer_unavailable"


def _record(outcome: str, reason: str | None = None) -> None:
    metrics.incr(
        "seer.anomaly_investigation.start",
        tags={"outcome": outcome, "reason": reason or "none"},
        sample_rate=1.0,
    )


def _is_last_attempt() -> bool:
    task_state = current_task()
    return task_state is not None and not task_state.retries_remaining


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _series_query(evidence: Mapping[str, Any]) -> tuple[str, str, str]:
    """The query for the series ADv2 fired on, from its evidence when it sends one."""
    series = evidence.get("series")
    if isinstance(series, Mapping):
        dataset, aggregate, query = (series.get(key) for key in ("dataset", "aggregate", "query"))
        if isinstance(dataset, str) and isinstance(aggregate, str) and isinstance(query, str):
            return dataset, aggregate, query
    return SIGNAL_QUERIES.get(str(evidence.get("signal")), _DEFAULT_QUERY)


def build_workflow_input(
    *,
    detector_id: int,
    project_id: int,
    project_slug: str,
    title: str,
    subtitle: str,
    evidence: Mapping[str, Any],
    evidence_lines: Sequence[str],
    detected_at: datetime,
    environment: str | None,
) -> dict[str, Any]:
    """The anomaly as a breached-metric source, which Seer's workflow input accepts.

    The incident window runs from the anomaly's start to a minute after detection, and the
    baseline is the hour before it. All of the detector's evidence goes along in the seed.
    """
    dataset, aggregate, query = _series_query(evidence)
    detected = detected_at.astimezone(UTC)
    started = _parse_time(evidence.get("started_at")) or detected - timedelta(minutes=5)
    started = min(started, detected - timedelta(minutes=1))
    end = detected + timedelta(minutes=1)
    baseline_start = started - timedelta(hours=1)
    direction = "below" if evidence.get("change_type") in _FALLING_CHANGES else "above"
    return {
        "type": "breached_metric",
        "detectorId": detector_id,
        "monitorId": detector_id,
        "monitorName": title,
        "metricQuery": query,
        "projectIds": [project_id],
        "project": {"id": project_id, "slug": project_slug},
        "environment": environment,
        "thresholdDirection": direction,
        "monitor": {
            "id": detector_id,
            "name": title,
            "dataset": dataset,
            "query": query,
            "aggregate": aggregate,
            "timeWindowSeconds": 60,
            "detectionType": "anomaly",
            "direction": direction,
            "environment": environment,
        },
        "analysisWindow": {
            "baselineStart": baseline_start.isoformat(),
            "breachStart": started.isoformat(),
            "end": end.isoformat(),
        },
        "openPeriod": {"start": started.isoformat(), "end": end.isoformat()},
        "baselinePeriod": {"start": baseline_start.isoformat(), "end": started.isoformat()},
        "seed": {
            "anomalyDetectionV2": True,
            "summary": "\n".join(line for line in (title, subtitle, *evidence_lines) if line),
            "evidence": dict(evidence),
            "detectedAt": detected.isoformat(),
        },
    }


def workflow_request_id(detector_id: int, occurrence_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"sentry:anomaly-investigation:{detector_id}:{occurrence_id}"))


def get_or_create_automation(organization: Organization) -> SeerWorkflowConfig:
    """The org's anomaly investigation automation, created enabled for all projects if missing.

    Users can narrow or disable it, which the detector then respects. A deleted one is
    created again by the next anomaly.

    Raises AutomationNotReady while another anomaly is creating it.
    """
    existing = (
        SeerWorkflowConfig.objects.filter(
            organization_id=organization.id, strategy=SeerWorkflowStrategy.ANOMALY_INVESTIGATION
        )
        .order_by("id")
        .first()
    )
    if existing is not None:
        return existing
    try:
        with locks.get(
            f"seer:anomaly-automation:{organization.id}",
            duration=30,
            name="seer_anomaly_automation",
        ).acquire():
            existing = (
                SeerWorkflowConfig.objects.filter(
                    organization_id=organization.id,
                    strategy=SeerWorkflowStrategy.ANOMALY_INVESTIGATION,
                )
                .order_by("id")
                .first()
            )
            if existing is not None:
                return existing
            workflow = SeerWorkflow.create(
                organization_id=organization.id,
                strategy=SeerWorkflowStrategy.ANOMALY_INVESTIGATION,
                enabled=True,
                scope=AllProjects(),
                name=AUTOMATION_NAME,
                service_account_grant=SeerServiceAccountGrant(
                    scopes=AUTOMATION_SCOPES, all_projects=True
                ),
            )
            logger.info(
                "seer.anomaly_investigation.automation_created",
                extra={"organization_id": organization.id, "config_id": workflow.config_id},
            )
            return workflow.get_config()
    except UnableToAcquireLock as error:
        raise AutomationNotReady("Another anomaly is creating the automation") from error


def _admit(
    config_id: int, organization_id: int, inputs: AnomalyInputs
) -> tuple[SeerWorkflowRunLifecycle, int] | SkipReason:
    """Record the anomaly's run and its one execution, or find the unfinished one a retry left.

    Returns the run and the execution to send, or why there is nothing to send.
    """
    definition = AnomalyInvestigationDefinition()
    try:
        with lock_config(organization_id, config_id) as config:
            if not definition.is_enabled(config):
                return SkipReason.AUTOMATION_DISABLED
            if not definition.covers(config, inputs.project_id, inputs.environment):
                return SkipReason.OUT_OF_SCOPE
            admitted = definition.admit_run(
                config,
                trigger_key=trigger_key_for(inputs.detector_id, inputs.occurrence_id),
                source=SeerWorkflowRunSource.DETECTOR,
                inputs=inputs,
            )
            if admitted.rejection is not None:
                return SkipReason.QUOTA_EXCEEDED
            run = admitted.lifecycle
            if admitted.created:
                run.start()
                (execution,) = run.create_executions([SeerWorkflowExecutionExtras()])
                run.start_execution(execution.id)
                return run, execution.id
            # A retry: send again only if the earlier attempt never finished.
            # A run has a single execution.
            unfinished = list(
                run.get_run()
                .executions.filter(status=SeerWorkflowExecutionStatus.RUNNING)
                .values_list("id", flat=True)
            )
            if not unfinished:
                return SkipReason.DUPLICATE
            return run, unfinished[0]
    except SeerWorkflowConfig.DoesNotExist:
        # Deleted since it was loaded; the next anomaly creates it again.
        return SkipReason.AUTOMATION_UNAVAILABLE


@instrumented_task(
    name="sentry.seer.workflows.anomaly_investigation.start_anomaly_investigation",
    namespace=seer_tasks,
    processing_deadline_duration=60,
    retry=Retry(times=3, delay=30, on=(SeerUnavailable, AutomationNotReady)),
    silo_mode=SiloMode.CELL,
)
def start_anomaly_investigation(
    *,
    detector_id: int,
    occurrence_id: str,
    title: str,
    subtitle: str,
    evidence: dict[str, Any],
    evidence_lines: list[str],
    detected_at: str,
    environment: str | None = None,
) -> None:
    """Start the anomaly verification workflow for one anomaly, through the org's anomaly automation.

    The run is recorded on the automation and runs as its service account. The automation must
    be enabled and cover the anomaly's project and environment, and its account must still
    hold an investigation scope and reach the project; otherwise the anomaly is skipped.

    The run and Seer's request id are both keyed by the occurrence, so retries and redelivery
    reuse the run an earlier attempt started.
    """
    detector = Detector.objects.select_related("project__organization").get_or_none(
        id=detector_id, project__isnull=False
    )
    if detector is None:
        _record("skipped", SkipReason.DETECTOR_MISSING)
        return
    project = detector.linked_project
    if project.status != ObjectStatus.ACTIVE:
        _record("skipped", SkipReason.PROJECT_INACTIVE)
        return
    organization = project.organization
    if not features.has(FEATURE, organization) or not features.has(
        "organizations:seer-automations", organization
    ):
        _record("skipped", SkipReason.FEATURE_DISABLED)
        return

    try:
        config = get_or_create_automation(organization)
    except WorkflowUpdateError as error:
        # For example, the org already has as many automations as it may.
        logger.warning(
            "seer.anomaly_investigation.automation_unavailable",
            extra={"organization_id": organization.id, "error": str(error)},
        )
        _record("skipped", SkipReason.AUTOMATION_UNAVAILABLE)
        return
    if config.service_account_id is None:
        # The account is created in control after the automation; it links back shortly.
        if _is_last_attempt():
            _record("skipped", SkipReason.AUTOMATION_NOT_READY)
            return
        raise AutomationNotReady("The automation's service account isn't linked yet")

    try:
        viewer = resolve_investigation_service_account(
            organization=organization,
            account_id=config.service_account_id,
            project_ids=[project.id],
        )
    except (PermissionDenied, NotebookValidationError) as error:
        # The account was disabled, lost its investigation scope, or can't reach the project.
        logger.warning(
            "seer.anomaly_investigation.creator_rejected",
            extra={
                "detector_id": detector.id,
                "config_id": config.id,
                "service_account_id": config.service_account_id,
                "error": type(error).__name__,
            },
        )
        _record("skipped", SkipReason.CREATOR_REJECTED)
        return

    detected = datetime.fromisoformat(detected_at)
    admitted = _admit(
        config.id,
        organization.id,
        AnomalyInputs(
            detector_id=detector.id,
            occurrence_id=occurrence_id,
            project_id=project.id,
            environment=environment,
            detected_at=detected,
            title=title,
            evidence=evidence,
        ),
    )
    if isinstance(admitted, SkipReason):
        _record("skipped", admitted)
        return
    run, execution_id = admitted

    workflow_input = build_workflow_input(
        detector_id=detector.id,
        project_id=project.id,
        project_slug=project.slug,
        title=title,
        subtitle=subtitle,
        evidence=evidence,
        evidence_lines=evidence_lines,
        detected_at=detected,
        environment=environment,
    )
    _send(viewer, run, execution_id, workflow_input, detector.id, occurrence_id, config.id)


def _send(
    viewer: ViewerContext,
    run: SeerWorkflowRunLifecycle,
    execution_id: int,
    workflow_input: dict[str, Any],
    detector_id: int,
    occurrence_id: str,
    config_id: int,
) -> None:
    with viewer_context_scope(viewer):
        response = forward_workflow_request(
            "POST",
            "/runs",
            operation="runs",
            data={
                "workflow": WORKFLOW_NAME,
                "requestId": workflow_request_id(detector_id, occurrence_id),
                "input": workflow_input,
            },
        )

    extra = {
        "organization_id": viewer.organization_id,
        "config_id": config_id,
        "detector_id": detector_id,
        "occurrence_id": occurrence_id,
        "status": response.status_code,
    }
    if response.status_code >= 500 or response.status_code in (408, 429):
        if not _is_last_attempt():
            raise SeerUnavailable(f"Seer returned {response.status_code}")
        logger.warning("seer.anomaly_investigation.seer_unavailable", extra=extra)
        run.complete_execution(
            execution_id,
            error=WorkflowRunError(
                code="dispatch_failed", message="Could not start the investigation."
            ),
        )
        _record("failed", SkipReason.SEER_UNAVAILABLE)
        return
    if response.status_code >= 400:
        # A rejected input or owner won't succeed on retry.
        logger.warning(
            "seer.anomaly_investigation.rejected",
            extra={**extra, "detail": str(response.data)[:1000]},
        )
        run.complete_execution(
            execution_id,
            error=WorkflowRunError(
                code="dispatch_failed", message="Seer rejected the investigation."
            ),
        )
        _record("skipped", SkipReason.REJECTED)
        return
    # The execution finishes when the workflow run writing the investigation does.
    try:
        link_workflow_run_output(
            run.get_run().executions.get(id=execution_id),
            organization_id=run.organization_id,
            request_id=UUID(workflow_request_id(detector_id, occurrence_id)),
        )
    except WorkflowRun.DoesNotExist:
        # Seer should save the run before it answers. A retry sends the
        # same request ID, which Seer answers with the run it already has.
        if not _is_last_attempt():
            raise SeerUnavailable("Seer accepted the run but it is not saved")
        logger.warning("seer.anomaly_investigation.run_not_saved", extra=extra)
        run.complete_execution(
            execution_id,
            error=WorkflowRunError(
                code="dispatch_failed", message="Could not start the investigation."
            ),
        )
        _record("failed", SkipReason.SEER_UNAVAILABLE)
        return
    logger.info("seer.anomaly_investigation.started", extra=extra)
    _record("started")
