from __future__ import annotations

from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import DefaultFieldsModel, FlexibleForeignKey, control_silo_model, sane_repr
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey


@control_silo_model
class ApiTokenOrganization(DefaultFieldsModel):
    """
    An organization that a personal token can access. It only counts when `all_organizations`
    is off on the token.

    An application's token has none of these. It uses the organizations of its authorization.
    """

    __relocation_scope__ = RelocationScope.Global

    # The unique constraint covers lookups by token.
    api_token = FlexibleForeignKey("sentry.ApiToken", db_index=False)
    organization_id = HybridCloudForeignKey("sentry.Organization", on_delete="CASCADE")

    class Meta:
        app_label = "sentry"
        db_table = "sentry_apitokenorganization"
        constraints = [
            models.UniqueConstraint(
                fields=["api_token", "organization_id"],
                name="sentry_apitokenorganization_unique",
            )
        ]

    __repr__ = sane_repr("api_token_id", "organization_id")
