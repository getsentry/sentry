"""SSO that a user has to complete to access their organizations."""

from __future__ import annotations

from collections.abc import Collection

from rest_framework.request import Request

from sentry.auth.services.access.service import access_service
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import organization_service
from sentry.utils.auth import has_completed_sso


def get_organization_ids_requiring_sso(
    request: Request, user_id: int, organization_ids: Collection[int]
) -> set[int]:
    """
    The user's organizations that require SSO that this session hasn't completed. It includes
    one that an owner can still open on the web without SSO.

    It can call other cells, so don't call it in a transaction.
    """
    provider_ids = {
        provider.organization_id: provider.id
        for provider in AuthProvider.objects.filter(organization_id__in=organization_ids)
        if not provider.flags.allow_unlinked
    }
    if not provider_ids:
        return set()
    linked_provider_ids = set(
        AuthIdentity.objects.filter(
            user_id=user_id, auth_provider_id__in=provider_ids.values()
        ).values_list("auth_provider_id", flat=True)
    )
    member_of = OrganizationMemberMapping.objects.filter(
        user_id=user_id, organization_id__in=provider_ids
    ).values_list("organization_id", flat=True)
    return {
        organization_id
        for organization_id in member_of
        # The session is checked first, since the identity check calls the cell.
        if not (
            provider_ids[organization_id] in linked_provider_ids
            and has_completed_sso(request, organization_id)
            and _is_sso_identity_valid(organization_id, user_id)
        )
    }


def _is_sso_identity_valid(organization_id: int, user_id: int) -> bool:
    context = organization_service.get_access_context(
        organization_id=organization_id, user_id=user_id, include_resource_ids=False
    )
    if context is None or context.member is None:
        return False
    return access_service.query_sso_state(
        organization_id=organization_id, is_super_user=False, member=context.member
    ).is_valid
