"""Lets a user choose the organizations that a token can access."""

from __future__ import annotations

import time
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from django.db.models import Q, QuerySet
from django.utils import timezone
from rest_framework import serializers
from rest_framework.request import Request

from sentry import options
from sentry.api.decorators import require_sudo
from sentry.api.exceptions import RecentSignInRequired, SsoRequired, get_sso_login_url
from sentry.auth.principal import require_user
from sentry.auth.services.access.service import access_service
from sentry.hybridcloud.services.organization_mapping.model import RpcOrganizationMapping
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiorganizationgrant import (
    ApiOrganizationGrant,
    get_current_grants,
    replicate_tokens,
)
from sentry.models.apitoken import ApiToken
from sentry.models.authprovider import AuthProvider
from sentry.organizations.services.organization import RpcOrganization, organization_service
from sentry.users.services.user.service import user_service
from sentry.utils.auth import AUTH_TIME_SESSION_KEY, has_completed_sso
from sudo.settings import COOKIE_AGE as SUDO_COOKIE_AGE


def are_token_organizations_enabled() -> bool:
    return options.get("api.token-organizations.enabled")


@dataclass(frozen=True)
class RequiredSso:
    """SSO that an organization requires from the user."""

    organization: RpcOrganization
    # The identity to record with a grant. None when the session still has to complete SSO.
    identity_id: int | None
    # Whether the user can access the organization on the web without SSO, for now.
    is_exempt: bool


@dataclass(frozen=True)
class OrganizationOption:
    """An organization the user can give a token access to."""

    organization: RpcOrganizationMapping
    # Where to complete SSO before choosing the organization. None when nothing is left to do.
    sso_login_url: str | None


@dataclass(frozen=True)
class OrganizationSelection:
    """The organizations the user chose, checked by `check_organization_selection`."""

    kept: frozenset[int]
    # Each new organization and the SSO identity it was granted with.
    added: Mapping[int, int | None]


class TokenOrganizationIdsField(serializers.ListField):
    child = serializers.IntegerField()

    def to_internal_value(self, data: list[object]) -> list[int]:
        if not are_token_organizations_enabled():
            raise serializers.ValidationError("Choosing organizations isn't available yet.")
        return super().to_internal_value(data)


def _get_required_sso(
    request: Request, user_id: int, organization_ids: Collection[int]
) -> dict[int, RequiredSso]:
    required = {}
    for provider in AuthProvider.objects.filter(organization_id__in=organization_ids):
        if provider.flags.allow_unlinked:
            continue
        context = organization_service.get_access_context(
            organization_id=provider.organization_id, user_id=user_id, include_resource_ids=False
        )
        if context is None or context.member is None:
            continue

        sso_state = access_service.query_sso_state(
            organization_id=provider.organization_id, is_super_user=False, member=context.member
        )
        identity = access_service.get_auth_identity_for_user(provider.id, user_id)
        is_complete = sso_state.is_valid and has_completed_sso(request, provider.organization_id)
        required[provider.organization_id] = RequiredSso(
            organization=context.organization,
            identity_id=identity.id if identity is not None and is_complete else None,
            is_exempt=not sso_state.is_required,
        )
    return required


def get_token_organization_options(request: Request) -> list[OrganizationOption]:
    user_id = require_user(request).id
    organizations = user_service.get_organizations(user_id=user_id, only_visible=True)
    required_sso = _get_required_sso(request, user_id, {org.id for org in organizations})

    def get_login_url(organization_id: int) -> str | None:
        sso = required_sso.get(organization_id)
        if sso is None or sso.identity_id is not None:
            return None
        return get_sso_login_url(sso.organization, request, link_identity=sso.is_exempt)

    return [
        OrganizationOption(organization=org, sso_login_url=get_login_url(org.id))
        for org in sorted(organizations, key=lambda org: org.name.lower())
    ]


def check_organization_selection(
    request: Request,
    organization_ids: Iterable[int],
    current_grants: QuerySet[ApiOrganizationGrant],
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
        raise serializers.ValidationError(
            {"organizationIds": ["You aren't a member of one of these organizations."]}
        )

    kept = chosen & {grant.organization_id for grant in get_current_grants(current_grants)}
    new = sorted(chosen - kept)
    required_sso = _get_required_sso(request, user_id, new)
    added: dict[int, int | None] = {}
    for organization_id in new:
        sso = required_sso.get(organization_id)
        if sso is not None and sso.identity_id is None:
            raise SsoRequired(
                organization=sso.organization, request=request, link_identity=sso.is_exempt
            )
        added[organization_id] = sso.identity_id if sso is not None else None

    if added:
        require_recent_sign_in(request)
    return OrganizationSelection(kept=kept, added=added)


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
    _save_grants(selection, api_token=token)
    token.update(all_organizations=False)


def save_authorization_organizations(
    authorization: ApiAuthorization, selection: OrganizationSelection
) -> None:
    """
    Limit an application to the selection, including the tokens it already has. Call it in a
    transaction that created or locked the authorization.
    """
    _save_grants(selection, api_authorization=authorization)
    authorization.update(all_organizations=False)
    replicate_tokens(
        ApiToken.objects.filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
            user_id=authorization.user_id,
            application_id=authorization.application_id,
            scoping_organization_id=authorization.organization_id,
        )
    )


def _save_grants(
    selection: OrganizationSelection,
    *,
    api_token: ApiToken | None = None,
    api_authorization: ApiAuthorization | None = None,
) -> None:
    grants = ApiOrganizationGrant.objects.filter(
        api_token=api_token, api_authorization=api_authorization
    )
    # An organization that another request removed since the check stays removed.
    grants.exclude(organization_id__in=selection.kept).delete()
    ApiOrganizationGrant.objects.bulk_create(
        ApiOrganizationGrant(
            api_token=api_token,
            api_authorization=api_authorization,
            organization_id=organization_id,
            sso_identity_id=sso_identity_id,
        )
        for organization_id, sso_identity_id in selection.added.items()
    )
