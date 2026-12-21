from __future__ import annotations

from datetime import timedelta

from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import DefaultFieldsModel, FlexibleForeignKey, cell_silo_model, sane_repr
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey

# Registers the integration health RPC in every silo: a cell only serves services it has imported.
from sentry.integrations.services.integration_health import integration_health_service  # noqa: F401

# How long a row stays after its last update. Rows of integrations that are still installed are
# updated every day, so only those of removed or disabled integrations expire.
INTEGRATION_HEALTH_TTL = timedelta(days=30)


class IntegrationRequirement(models.TextChoices):
    # Sentry can reach the provider and log in to it.
    ACCESS = "access"


@cell_silo_model
class IntegrationHealth(DefaultFieldsModel):
    """
    Whether an organization's integration meets a requirement, and if not, why and since when.

    One row per organization, integration and requirement. A row with no `reason` meets the
    requirement. Customers see the problems, so only those they can fix are recorded.
    """

    __relocation_scope__ = RelocationScope.Excluded

    organization = FlexibleForeignKey("sentry.Organization")
    integration_id = HybridCloudForeignKey("sentry.Integration", on_delete="CASCADE")
    requirement = models.CharField(max_length=32, choices=IntegrationRequirement.choices)

    # Why the requirement isn't met, such as a halt reason. None when it is.
    reason = models.CharField(max_length=256, null=True)
    # When the current problem started. Kept while the reason changes, cleared on success.
    first_failed_at = models.DateTimeField(null=True)
    last_failed_at = models.DateTimeField(null=True)
    last_success_at = models.DateTimeField(null=True)
    # When the customer was told about the current problem.
    notified_at = models.DateTimeField(null=True)
    date_expires = models.DateTimeField(db_index=True)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_integrationhealth"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "integration_id", "requirement"],
                name="sentry_integrationhealth_org_integration_requirement_unique",
            ),
        ]

    __repr__ = sane_repr("organization_id", "integration_id", "requirement", "reason")
