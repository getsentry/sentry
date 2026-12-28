from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import models
from django.db.models import Q, QuerySet
from django.utils import timezone

from sentry.backup.scopes import RelocationScope
from sentry.db.models import FlexibleForeignKey, Model, control_silo_model, sane_repr
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.models.apiscopes import HasApiScopes

if TYPE_CHECKING:
    from sentry.models.apitoken import ApiToken


@control_silo_model
class ApiAuthorization(Model, HasApiScopes):
    """
    Tracks which scopes a user has authorized for a given application.

    This is used to determine when we need re-prompt a user, as well as track
    overall approved applications (vs individual tokens).
    """

    __relocation_scope__ = {RelocationScope.Global, RelocationScope.Config}

    # users can generate tokens without being application-bound
    application = FlexibleForeignKey("sentry.ApiApplication", null=True)
    user = FlexibleForeignKey("sentry.User")
    date_added = models.DateTimeField(default=timezone.now)

    # APIAuthorization is usually per user but in cases of some application permissions
    # we want to limit it to one organization of that user. If null the authorization is user level
    organization_id = HybridCloudForeignKey(
        "sentry.Organization",
        db_index=True,
        null=True,
        on_delete="CASCADE",
    )

    # Off when the user chose organizations. The application's tokens can then only access its
    # ApiAuthorizationOrganization rows.
    all_organizations = models.BooleanField(default=True, db_default=True)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_apiauthorization"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "application"],
                name="apiauthorization_user_app",
                condition=Q(organization_id__isnull=True),
            ),
            models.UniqueConstraint(
                fields=["user", "application", "organization_id"],
                name="apiauthorization_user_app_org",
                condition=Q(organization_id__isnull=False),
            ),
        ]

    __repr__ = sane_repr("user_id", "application_id")

    def get_tokens(self) -> QuerySet[ApiToken]:
        """The tokens that the application holds under this authorization."""
        from sentry.models.apitoken import ApiToken

        return ApiToken.objects.filter(
            user_id=self.user_id,
            application_id=self.application_id,
            scoping_organization_id=self.organization_id,
        )

    @property
    def organization_ids(self) -> list[int] | None:
        """
        The organizations the application can access, or None when it can access all of the
        user's.
        """
        from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization

        if self.all_organizations:
            return None
        return sorted(
            ApiAuthorizationOrganization.objects.filter(api_authorization=self).values_list(
                "organization_id", flat=True
            )
        )

    def get_relocation_scope(self) -> RelocationScope:
        if getattr(self, "application_id", None) is not None:
            # TODO(getsentry/team-ospo#188): this should be extension scope once that gets added.
            return RelocationScope.Global

        return RelocationScope.Config
