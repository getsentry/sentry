from django.db import models
from django.utils import timezone

from sentry.backup.scopes import RelocationScope
from sentry.db.models import DefaultFieldsModel, FlexibleForeignKey, cell_silo_model


class AnomalyEventStatus(models.TextChoices):
    OPEN = "open"
    RESOLVED = "resolved"
    # Detected, but the evaluator rejected it, so it was never reported or investigated.
    RULED_OUT = "ruled_out"


@cell_silo_model
class AnomalyDetectionEvent(DefaultFieldsModel):
    """One anomaly the detector found, kept after the evaluator's Redis state expires.

    Reported anomalies are keyed by the evaluator's anomaly id and move from open to
    resolved. Rejected changes are keyed by their episode and stay ruled out.
    """

    __relocation_scope__ = RelocationScope.Excluded

    organization = FlexibleForeignKey("sentry.Organization")
    project = FlexibleForeignKey("sentry.Project")
    group_key = models.CharField(max_length=255)
    status = models.CharField(max_length=16, choices=AnomalyEventStatus.choices)
    # Why the evaluator rejected it. Only set for ruled out events.
    reason = models.CharField(max_length=32, null=True)
    urgency = models.CharField(max_length=16, null=True)
    title = models.CharField(max_length=255)
    environment = models.CharField(max_length=64, blank=True)
    signal = models.CharField(max_length=32)
    metric = models.CharField(max_length=32)
    dimension_value = models.TextField(blank=True)
    change_type = models.CharField(max_length=32)
    actual = models.FloatField(null=True)
    expected = models.FloatField(null=True)
    # When the change started, and when the detector reported or dropped it.
    started_at = models.DateTimeField()
    detected_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "group_key"], name="anomaly_event_unique_group_key"
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-started_at"],
                name="anomaly_event_org_status_start",
            ),
        ]
