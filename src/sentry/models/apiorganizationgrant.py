from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from django.db import models
from django.db.models import Q

from sentry.backup.scopes import RelocationScope
from sentry.db.models import DefaultFieldsModel, FlexibleForeignKey, control_silo_model, sane_repr
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey

if TYPE_CHECKING:
    from sentry.auth.services.auth import AuthenticatedToken
    from sentry.hybridcloud.models.apitokenreplica import ApiTokenReplica
    from sentry.models.apitoken import ApiToken


@control_silo_model
class ApiOrganizationGrant(DefaultFieldsModel):
    """
    An organization that a personal token, or an application the user authorized, may access.

    A grant only counts when `all_organizations` is off on its parent. An application's tokens
    use the grants of its authorization.
    """

    __relocation_scope__ = RelocationScope.Global

    # The unique constraints below cover lookups by parent, so no separate indexes.
    api_token = FlexibleForeignKey("sentry.ApiToken", null=True, db_index=False)
    api_authorization = FlexibleForeignKey("sentry.ApiAuthorization", null=True, db_index=False)
    organization_id = HybridCloudForeignKey("sentry.Organization", on_delete="CASCADE")
    # The SSO identity the user signed in with to grant access. Null when the organization didn't
    # require SSO at the time, or when the identity is gone.
    sso_identity = FlexibleForeignKey("sentry.AuthIdentity", null=True, on_delete=models.SET_NULL)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_apiorganizationgrant"
        constraints = [
            models.CheckConstraint(
                condition=Q(api_token__isnull=True, api_authorization__isnull=False)
                | Q(api_token__isnull=False, api_authorization__isnull=True),
                name="apiorganizationgrant_one_parent",
            ),
            models.UniqueConstraint(
                fields=["api_token", "organization_id"],
                condition=Q(api_token__isnull=False),
                name="apiorganizationgrant_token_org",
            ),
            models.UniqueConstraint(
                fields=["api_authorization", "organization_id"],
                condition=Q(api_authorization__isnull=False),
                name="apiorganizationgrant_auth_org",
            ),
        ]

    __repr__ = sane_repr("api_token_id", "api_authorization_id", "organization_id")


class OrganizationAccess(NamedTuple):
    """The organizations a token may access, in the form its copies in the cells have."""

    # None means all of its user's, empty means none.
    organization_ids: list[int] | None
    sso_identity_ids: list[int]


def get_organization_access(
    token: AuthenticatedToken | ApiToken | ApiTokenReplica,
) -> OrganizationAccess:
    from sentry.models.apitoken import ApiToken

    if not isinstance(token, ApiToken):
        return OrganizationAccess(token.organization_ids, token.sso_identity_ids)

    grants = get_organization_grants(token)
    if grants is None:
        return OrganizationAccess(organization_ids=None, sso_identity_ids=[])
    return OrganizationAccess(
        organization_ids=[grant.organization_id for grant in grants],
        sso_identity_ids=[
            grant.sso_identity_id for grant in grants if grant.sso_identity_id is not None
        ],
    )


def get_organization_grants(token: ApiToken) -> list[ApiOrganizationGrant] | None:
    """
    The organizations a token may access, or None when it may access all of its user's.

    A limited token whose authorization is gone gets an empty list, never None.
    """
    from sentry.models.apiauthorization import ApiAuthorization

    if token.application_id is None:
        if token.all_organizations:
            return None
        return list(
            ApiOrganizationGrant.objects.filter(api_token=token).order_by("organization_id")
        )

    authorization = ApiAuthorization.objects.get_or_none(
        user_id=token.user_id,
        application_id=token.application_id,
        organization_id=token.scoping_organization_id,
    )
    if token.all_organizations and (authorization is None or authorization.all_organizations):
        return None
    if authorization is None:
        return []
    return list(
        ApiOrganizationGrant.objects.filter(api_authorization=authorization).order_by(
            "organization_id"
        )
    )
