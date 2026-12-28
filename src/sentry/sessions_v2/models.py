from __future__ import annotations

from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import DefaultFieldsModel, FlexibleForeignKey, cell_silo_model, sane_repr
from sentry.db.models.fields.encryption import EncryptedCharField
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey


class HealthMarkerKind(models.TextChoices):
    # The query runs over session rows (the `sessions` dataset).
    SESSION = "session", "Session"
    # The query runs over classifier results of conversations (enrichment attributes), and a
    # session is marked when one of its conversations matches.
    CONVERSATION = "conversation", "Conversation"


@cell_silo_model
class HealthMarker(DefaultFieldsModel):
    """A saved session query that marks sessions as unhealthy in a way the team cares about.

    Platform defaults (Crashed, ANR, Errored, Unhandled) live in code, in
    `sentry.sessions_v2.health_markers.DEFAULT_HEALTH_MARKERS`, not in this table.
    """

    __relocation_scope__ = RelocationScope.Organization

    organization = FlexibleForeignKey("sentry.Organization", on_delete=models.CASCADE)
    # None applies the marker to every project of the organization.
    project = FlexibleForeignKey("sentry.Project", null=True, on_delete=models.CASCADE)

    name = models.CharField(max_length=256)
    query = models.TextField()
    kind = models.CharField(
        max_length=16, choices=HealthMarkerKind.choices, default=HealthMarkerKind.SESSION
    )

    created_by_id = HybridCloudForeignKey("sentry.User", null=True, on_delete="SET_NULL")

    class Meta:
        app_label = "sessions_v2"
        db_table = "sessions_v2_healthmarker"
        indexes = [
            models.Index(fields=["organization", "date_added"], name="sessions_v2_hm_org_date_idx"),
        ]

    __repr__ = sane_repr("organization_id", "project_id", "name", "kind")


@cell_silo_model
class FlagGuardrailRollback(DefaultFieldsModel):
    """Where a flag rollout guardrail (`sentry.sessions_v2.flag_guardrail`) tells the flag
    provider to turn its flag off, and what came of the last call. The URL (a LaunchDarkly
    trigger URL is itself the credential) and the token are encrypted and never returned by the
    API."""

    __relocation_scope__ = RelocationScope.Excluded

    organization = FlexibleForeignKey("sentry.Organization", on_delete=models.CASCADE)
    detector = FlexibleForeignKey("workflow_engine.Detector", on_delete=models.CASCADE, unique=True)
    # launchdarkly, unleash, statsig or generic.
    provider = models.CharField(max_length=32)
    url = EncryptedCharField(max_length=2048)
    # Empty when the provider needs none (a trigger URL, or a signed webhook).
    token = EncryptedCharField(max_length=512, blank=True, default="")
    # Call the provider on its own when the guardrail goes to high priority. Otherwise only the
    # issue and its automations act, and a person rolls back from the flag's page.
    automatic = models.BooleanField(default=True)
    last_called_at = models.DateTimeField(null=True)
    last_status = models.IntegerField(null=True)
    last_error = models.TextField(null=True)
    last_group_key = models.CharField(max_length=200, null=True)

    class Meta:
        app_label = "sessions_v2"
        db_table = "sessions_v2_flagguardrailrollback"

    __repr__ = sane_repr("organization_id", "detector_id", "provider")


@cell_silo_model
class SessionSloStatus(DefaultFieldsModel):
    """A session SLO's last evaluation, written by the monitor task
    (`sentry.sessions_v2.monitors.store_slo_status`) and read by the SLO page, so the page
    doesn't query the sessions dataset per SLO per request. `cohorts` is the list of
    `SloCohortStatus` the page returns."""

    __relocation_scope__ = RelocationScope.Excluded

    detector = FlexibleForeignKey("workflow_engine.Detector", on_delete=models.CASCADE, unique=True)
    evaluated_at = models.DateTimeField()
    cohorts = models.JSONField(default=list)
    # Why the SLO couldn't be evaluated: its marker is gone, or its query no longer resolves.
    error = models.TextField(null=True)

    class Meta:
        app_label = "sessions_v2"
        db_table = "sessions_v2_sessionslostatus"

    __repr__ = sane_repr("detector_id", "evaluated_at")
