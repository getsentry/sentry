from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, NamedTuple

from django.db import models, router, transaction
from django.db.models import Q, QuerySet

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


def get_authorization_grants(
    application_id: int, user_id: int, organization_id: int | None
) -> QuerySet[ApiOrganizationGrant]:
    return ApiOrganizationGrant.objects.filter(
        api_authorization__application_id=application_id,
        api_authorization__user_id=user_id,
        api_authorization__organization_id=organization_id,
    )


def get_current_grants(grants: QuerySet[ApiOrganizationGrant]) -> list[ApiOrganizationGrant]:
    """
    Leave out grants that no longer count because the organization's SSO changed. The user has
    to add those organizations again.
    """
    from sentry.models.authprovider import AuthProvider

    found = list(grants.select_related("sso_identity").order_by("organization_id"))
    required_providers = {
        provider.organization_id: provider.id
        for provider in AuthProvider.objects.filter(
            organization_id__in={grant.organization_id for grant in found}
        )
        if not provider.flags.allow_unlinked
    }
    return [
        grant
        for grant in found
        if grant.organization_id not in required_providers
        or (
            grant.sso_identity is not None
            and grant.sso_identity.auth_provider_id == required_providers[grant.organization_id]
        )
    ]


def delete_member_grants(user_id: int, organization_id: int) -> None:
    """Take the organization away from the user's tokens and applications."""
    from sentry.hybridcloud.models.outbox import outbox_context
    from sentry.models.apiauthorization import ApiAuthorization
    from sentry.models.apitoken import ApiToken

    with outbox_context(transaction.atomic(router.db_for_write(ApiOrganizationGrant)), flush=False):
        # Wait for tokens that are being issued, so that they are found below.
        list(
            ApiAuthorization.objects.select_for_update(of=("self",))
            .filter(user_id=user_id, apiorganizationgrant__organization_id=organization_id)
            .order_by("id")
        )
        grants = ApiOrganizationGrant.objects.filter(
            Q(api_token__user_id=user_id) | Q(api_authorization__user_id=user_id),
            organization_id=organization_id,
        )
        tokens = Q()
        for grant in grants.select_related("api_authorization"):
            authorization = grant.api_authorization
            tokens |= (
                Q(id=grant.api_token_id)
                if authorization is None
                else Q(
                    user_id=user_id,
                    application_id=authorization.application_id,
                    scoping_organization_id=authorization.organization_id,
                )
            )
        if not tokens:
            return

        grants.delete()
        replicate_tokens(ApiToken.objects.filter(tokens))


def replicate_tokens(tokens: Iterable[ApiToken]) -> None:
    """Send the tokens' organizations to the cells again, after their grants changed."""
    for token in tokens:
        for outbox in token.outboxes_for_update():
            outbox.save()
