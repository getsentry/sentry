"""Lets a user choose the organizations that a token can access."""

from __future__ import annotations

import time
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from rest_framework import serializers
from rest_framework.request import Request

from sentry import options
from sentry.api.decorators import require_sudo
from sentry.api.exceptions import RecentSignInRequired, SsoRequired, get_sso_login_url
from sentry.auth.principal import require_user
from sentry.auth.services.access.service import access_service
from sentry.auth.services.auth.serial import serialize_auth_provider
from sentry.hybridcloud.services.organization_mapping import (
    RpcOrganizationMapping,
    organization_mapping_service,
)
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization
from sentry.models.apitoken import ApiToken
from sentry.models.apitokenorganization import ApiTokenOrganization
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import (
    RpcOrganizationMemberSummary,
    organization_service,
)
from sentry.users.services.user.service import user_service
from sentry.utils.auth import AUTH_TIME_SESSION_KEY, has_completed_sso
from sudo.settings import COOKIE_AGE as SUDO_COOKIE_AGE


def are_token_organizations_enabled() -> bool:
    return options.get("api.token-organizations.enabled")


@dataclass(frozen=True)
class RequiredSso:
    """SSO that an organization requires from the user."""

    organization: RpcOrganizationMapping
    # Whether the session has completed it.
    is_complete: bool
    # Whether the user can access the organization on the web without SSO, for now.
    is_exempt: bool


@dataclass(frozen=True)
class OrganizationSelection:
    """The organizations the user chose, checked by `check_organization_selection`."""

    kept: frozenset[int]
    added: frozenset[int]


class NotAMember(serializers.ValidationError):
    def __init__(self) -> None:
        super().__init__({"organizationIds": ["Choose only organizations you're a member of."]})


class TokenOrganizationIdsField(serializers.ListField):
    child = serializers.IntegerField()

    def to_internal_value(self, data: list[object]) -> list[int]:
        if not are_token_organizations_enabled():
            raise serializers.ValidationError("You can't choose organizations yet.")
        return super().to_internal_value(data)


def _get_required_sso(
    request: Request, user_id: int, organization_ids: Collection[int]
) -> dict[int, RequiredSso]:
    providers = {
        provider.organization_id: provider
        for provider in AuthProvider.objects.filter(organization_id__in=organization_ids)
        if not provider.flags.allow_unlinked
    }
    if not providers:
        return {}
    linked_provider_ids = set(
        AuthIdentity.objects.filter(
            user_id=user_id, auth_provider__in=providers.values()
        ).values_list("auth_provider_id", flat=True)
    )
    member_ids = dict(
        OrganizationMemberMapping.objects.filter(
            user_id=user_id, organization_id__in=providers
        ).values_list("organization_id", "organizationmember_id")
    )

    required = {}
    for organization in organization_mapping_service.get_many(organization_ids=list(member_ids)):
        provider = providers[organization.id]
        is_linked = provider.id in linked_provider_ids
        required[organization.id] = RequiredSso(
            organization=organization,
            # The session is checked first, since the identity check calls the cell.
            is_complete=(
                is_linked
                and has_completed_sso(request, organization.id)
                and _is_sso_identity_valid(organization.id, user_id)
            ),
            is_exempt=(
                not is_linked and _can_skip_sso(provider, member_ids[organization.id], user_id)
            ),
        )
    return required


def _is_sso_identity_valid(organization_id: int, user_id: int) -> bool:
    context = organization_service.get_access_context(
        organization_id=organization_id, user_id=user_id, include_resource_ids=False
    )
    if context is None or context.member is None:
        return False
    return access_service.query_sso_state(
        organization_id=organization_id, is_super_user=False, member=context.member
    ).is_valid


def _can_skip_sso(provider: AuthProvider, member_id: int | None, user_id: int) -> bool:
    if member_id is None:
        return False
    return access_service.can_override_sso_as_owner(
        serialize_auth_provider(provider),
        RpcOrganizationMemberSummary(
            id=member_id, organization_id=provider.organization_id, user_id=user_id
        ),
    )


def get_sso_login_urls(
    request: Request, organization_ids: Collection[int]
) -> dict[int, str | None]:
    """Where the user completes SSO for each organization. None when nothing is left to do."""
    required_sso = _get_required_sso(request, require_user(request).id, organization_ids)

    def get_login_url(organization_id: int) -> str | None:
        sso = required_sso.get(organization_id)
        if sso is None or sso.is_complete:
            return None
        return get_sso_login_url(sso.organization, request, link_identity=sso.is_exempt)

    return {organization_id: get_login_url(organization_id) for organization_id in organization_ids}


def check_organization_selection(
    request: Request,
    organization_ids: Iterable[int],
    current_ids: Collection[int],
) -> OrganizationSelection:
    """
    Check that the user may give a token these organizations. Adding one takes a recent sign-in,
    and SSO if the organization requires it. Keeping or removing one takes neither.

    This can call other cells, so don't call it in a transaction.
    """
    user_id = require_user(request).id
    chosen = frozenset(organization_ids)
    member_of = {
        org.id for org in user_service.get_organizations(user_id=user_id, only_visible=True)
    }
    if not chosen <= member_of:
        raise NotAMember

    kept = chosen.intersection(current_ids)
    added = chosen - kept
    for _, sso in sorted(_get_required_sso(request, user_id, added).items()):
        if not sso.is_complete:
            raise SsoRequired(
                organization=sso.organization, request=request, link_identity=sso.is_exempt
            )

    if added:
        require_recent_sign_in(request)
    return OrganizationSelection(kept=kept, added=added)


def lock_added_memberships(user_id: int, selection: OrganizationSelection) -> None:
    """
    Check again that the user is in the organizations they add, and keep them from leaving one
    until the transaction ends. Otherwise the token could keep an organization they just left.

    Call it before locking the token or authorization, which is the order that removing a
    member uses.
    """
    member_of = set(
        OrganizationMemberMapping.objects.select_for_update()
        .filter(user_id=user_id, organization_id__in=selection.added)
        .order_by("id")
        .values_list("organization_id", flat=True)
    )
    if not selection.added <= member_of:
        raise NotAMember


def get_organization_names(user_id: int, organization_ids: Collection[int]) -> list[str]:
    organizations = user_service.get_organizations(user_id=user_id, only_visible=True)
    return sorted(org.name for org in organizations if org.id in organization_ids)


def require_recent_sign_in(request: Request) -> None:
    """Like `require_sudo`, but also covers users who have no password to confirm."""
    require_sudo(request)
    if require_user(request).has_usable_password():
        return
    signed_in_at = request.session.get(AUTH_TIME_SESSION_KEY)
    if not isinstance(signed_in_at, (int, float)) or time.time() - signed_in_at > SUDO_COOKIE_AGE:
        raise RecentSignInRequired


def save_token_organizations(token: ApiToken, selection: OrganizationSelection) -> None:
    """
    Limit a personal token to the selection. Call it in a transaction that created or locked
    the token.
    """
    organizations = ApiTokenOrganization.objects.filter(api_token=token)
    # An organization that another request removed since the check stays removed.
    organizations.exclude(organization_id__in=selection.kept).delete()
    ApiTokenOrganization.objects.bulk_create(
        ApiTokenOrganization(api_token=token, organization_id=organization_id)
        for organization_id in selection.added
    )
    token.update(all_organizations=False)


def save_authorization_organizations(
    authorization: ApiAuthorization, selection: OrganizationSelection
) -> None:
    """
    Limit an application to the selection, including the tokens it already has. Call it in a
    transaction that created or locked the authorization.
    """
    organizations = ApiAuthorizationOrganization.objects.filter(api_authorization=authorization)
    # An organization that another request removed since the check stays removed.
    removed, _ = organizations.exclude(organization_id__in=selection.kept).delete()
    ApiAuthorizationOrganization.objects.bulk_create(
        ApiAuthorizationOrganization(
            api_authorization=authorization, organization_id=organization_id
        )
        for organization_id in selection.added
    )
    if not (removed or selection.added or authorization.all_organizations):
        # Most approvals repeat an earlier one, so its tokens have nothing to send.
        return
    authorization.update(all_organizations=False)
    # This also sends the organizations to the cells. Expired tokens need it too, since the
    # application can be refreshing one right now.
    for token in authorization.get_tokens():
        token.update(all_organizations=False)
