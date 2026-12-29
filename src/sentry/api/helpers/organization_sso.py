"""SSO that a user has to complete to access their organizations."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from rest_framework.request import Request

from sentry.api.exceptions import get_sso_login_url
from sentry.auth.principal import require_user
from sentry.auth.services.access.service import access_service
from sentry.auth.services.auth.serial import serialize_auth_provider
from sentry.hybridcloud.services.organization_mapping import (
    RpcOrganizationMapping,
    organization_mapping_service,
)
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import (
    RpcOrganizationMemberSummary,
    organization_service,
)
from sentry.utils.auth import has_completed_sso


@dataclass(frozen=True)
class RequiredSso:
    """SSO that an organization requires from the user."""

    organization: RpcOrganizationMapping
    # Whether the session has completed it.
    is_complete: bool
    # Whether the user can access the organization on the web without SSO, for now.
    is_exempt: bool


def get_required_sso(
    request: Request, user_id: int, organization_ids: Collection[int]
) -> dict[int, RequiredSso]:
    """
    The SSO of each organization that requires it from the user. Organizations that don't are
    left out. It can call other cells, so don't call it in a transaction.
    """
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
    required_sso = get_required_sso(request, require_user(request).id, organization_ids)

    def get_login_url(organization_id: int) -> str | None:
        sso = required_sso.get(organization_id)
        if sso is None or sso.is_complete:
            return None
        return get_sso_login_url(sso.organization, request, link_identity=sso.is_exempt)

    return {organization_id: get_login_url(organization_id) for organization_id in organization_ids}
