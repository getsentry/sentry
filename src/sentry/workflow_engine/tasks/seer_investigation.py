from __future__ import annotations

import logging
from enum import StrEnum
from typing import TYPE_CHECKING

from rest_framework.exceptions import PermissionDenied
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task

from sentry.constants import ObjectStatus
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import workflow_engine_tasks
from sentry.utils import metrics
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.types import DetectorId

if TYPE_CHECKING:
    from sentry.investigations.services.anomaly import AnomalyInput

logger = logging.getLogger(__name__)


class SkipReason(StrEnum):
    NO_SERVICE_ACCOUNT = "no_service_account"
    DETECTOR_MISSING = "detector_missing"
    PROJECT_INACTIVE = "project_inactive"
    CREATOR_REJECTED = "creator_rejected"
    ALREADY_INVESTIGATING = "already_investigating"
    REJECTED = "rejected"


def record_investigation_started(detector_type: str) -> None:
    metrics.incr(
        "workflow_engine.seer_investigation.started",
        tags={"detector_type": detector_type},
        sample_rate=1,
    )


def record_investigation_skipped(detector_type: str, reason: SkipReason) -> None:
    metrics.incr(
        "workflow_engine.seer_investigation.skipped",
        tags={"detector_type": detector_type, "reason": reason},
        sample_rate=1,
    )


def _is_final_attempt() -> bool:
    task_state = current_task()
    return task_state is not None and not task_state.retries_remaining


@instrumented_task(
    name="sentry.workflow_engine.tasks.seer_investigation.create_detector_investigation",
    namespace=workflow_engine_tasks,
    processing_deadline_duration=60,
    retry=Retry(times=3, delay=30, on=(Exception,)),
    silo_mode=SiloMode.CELL,
)
def create_detector_investigation(
    detector_id: DetectorId,
    detector_type: str,
    service_account_id: int,
    investigation_workflow: str,
    source: AnomalyInput,
    occurrence_id: str,
) -> None:
    """
    Start the Seer investigation for a detector trigger.

    The detector has already committed its state, so a transient failure must retry here
    rather than be lost. Creation is keyed on the trigger's occurrence UUID, so a retry reuses
    the investigation an earlier attempt created.

    A rejected service account can't succeed on retry and is skipped.
    """
    from sentry.investigations.services.anomaly import start_detector_investigation_workflow
    from sentry.notebooks.services.notebooks import NotebookValidationError

    detector = Detector.objects.select_related("project__organization").get_or_none(
        id=detector_id, project__isnull=False
    )
    if detector is None:
        record_investigation_skipped(detector_type, SkipReason.DETECTOR_MISSING)
        return

    project = detector.linked_project
    if project.status != ObjectStatus.ACTIVE:
        record_investigation_skipped(detector_type, SkipReason.PROJECT_INACTIVE)
        return

    try:
        started = start_detector_investigation_workflow(
            organization=project.organization,
            service_account_id=service_account_id,
            project_ids=[project.id],
            workflow=investigation_workflow,
            input=source,
            request_id=occurrence_id,
            final_attempt=_is_final_attempt(),
        )

    except (PermissionDenied, NotebookValidationError) as error:
        # An expected configuration state, not a bug: the account was disabled, lost its
        # investigation scope, or can't reach the project.
        logger.warning(
            "workflow_engine.seer_investigation.creator_rejected",
            extra={
                "detector_id": detector.id,
                "service_account_id": service_account_id,
                "error": type(error).__name__,
            },
        )
        record_investigation_skipped(detector_type, SkipReason.CREATOR_REJECTED)
        return

    # TODO: Record ALREADY_INVESTIGATING once Seer's /runs response says whether it reused
    # an existing run for this requestId.
    if not started:
        record_investigation_skipped(detector_type, SkipReason.REJECTED)
        return

    record_investigation_started(detector_type)
