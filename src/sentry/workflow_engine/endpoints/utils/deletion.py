from django.db import router, transaction
from rest_framework.request import Request

from sentry import audit_log
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.models.organization import Organization
from sentry.utils.audit import create_audit_entry
from sentry.workflow_engine.models import Detector


def schedule_detector_deletion(
    request: Request, organization: Organization, detector: Detector
) -> None:
    """Schedules a detector for deletion and records it in the audit log."""
    with transaction.atomic(router.db_for_write(Detector)):
        CellScheduledDeletion.schedule(detector, days=0, actor=request.user)
        create_audit_entry(
            request=request,
            organization=organization,
            target_object=detector.id,
            event=audit_log.get_event_id("DETECTOR_REMOVE"),
            data=detector.get_audit_log_data(),
        )
        detector.update(status=ObjectStatus.PENDING_DELETION)
