"""
Customers paste the external ID into their role's trust policy, so it must be
stored before setup returns the CloudFormation template and stay stable across
setup restarts and reinstalls.
"""

from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import DefaultFieldsModel, FlexibleForeignKey, cell_silo_model


@cell_silo_model
class AwsSeerExternalId(DefaultFieldsModel):
    """The AWS trust identifier issued to an organization before it installs AWS for Seer."""

    __relocation_scope__ = RelocationScope.Global

    organization = FlexibleForeignKey("sentry.Organization", db_index=False)
    external_id = models.CharField(max_length=256)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_awsseerexternalid"
        constraints = [
            models.UniqueConstraint(fields=["organization"], name="sentry_awsseerexternalid_org")
        ]
