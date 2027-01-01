from __future__ import annotations

from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import DefaultFieldsModel, FlexibleForeignKey, control_silo_model, sane_repr
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey


@control_silo_model
class ApiAuthorizationOrganization(DefaultFieldsModel):
    """
    An organization that an application can access for the user who authorized it. It only
    counts when `all_organizations` is off on the authorization.

    Every token the application holds for that user follows this list.
    """

    __relocation_scope__ = RelocationScope.Global

    # The unique constraint covers lookups by authorization.
    api_authorization = FlexibleForeignKey("sentry.ApiAuthorization", db_index=False)
    organization_id = HybridCloudForeignKey("sentry.Organization", on_delete="CASCADE")

    class Meta:
        app_label = "sentry"
        db_table = "sentry_apiauthorizationorganization"
        constraints = [
            models.UniqueConstraint(
                fields=["api_authorization", "organization_id"],
                name="sentry_apiauthorizationorganization_unique",
            )
        ]

    __repr__ = sane_repr("api_authorization_id", "organization_id")
