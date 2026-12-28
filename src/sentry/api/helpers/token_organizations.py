"""
Limits a user token to the organizations its user chose. `get_organization_grants` in
`sentry.models.apiorganizationgrant` says which those are.
"""

from __future__ import annotations

from collections.abc import Collection

from rest_framework.request import Request

from sentry import options
from sentry.api.exceptions import TokenOrganizationRequired, ViewerContextOrganizationMismatch
from sentry.auth.services.access.service import access_service
from sentry.models.apiorganizationgrant import get_organization_access
from sentry.models.apitoken import is_api_token_auth
from sentry.organizations.services.organization.model import (
    RpcOrganizationMemberSummary,
    RpcUserOrganizationContext,
)
from sentry.utils.auth import is_user_from_viewer_context


def get_token_organization_ids(auth: object) -> list[int] | None:
    """The organizations the token is limited to, or None when it isn't limited."""
    if not is_api_token_auth(auth):
        return None
    return get_organization_access(auth).organization_ids


def get_viewer_context_organization_id(request: Request) -> int | None:
    """
    The organization that a service, such as Seer, works in for the user. None when the request
    isn't from a service, or the service didn't name an organization.

    The service's request doesn't say which token started its work, so it can't be checked
    against that token's organizations. The token had access to this one.
    """
    if not is_user_from_viewer_context(request) or not options.get(
        "api.token-organizations.enabled"
    ):
        return None
    return getattr(request, "viewer_context_organization_id", None)


def get_request_organization_ids(request: Request) -> list[int] | None:
    """The organizations the request is limited to, or None when it isn't limited."""
    organization_id = get_viewer_context_organization_id(request)
    if organization_id is not None:
        return [organization_id]
    return get_token_organization_ids(request.auth)


def check_viewer_context_organization(
    request: Request, organization_context: RpcUserOrganizationContext
) -> None:
    organization_id = get_viewer_context_organization_id(request)
    # Like a token, it keeps the access of a non-member to organizations the user isn't in.
    if organization_context.member is not None and organization_id not in (
        None,
        organization_context.organization.id,
    ):
        raise ViewerContextOrganizationMismatch


def get_token_organization_error(
    auth: object, organization_context: RpcUserOrganizationContext
) -> TokenOrganizationRequired | None:
    """
    Return why the token can't act as a member of the organization, if it can't.

    A token never has more access than a non-member to an organization its user isn't in, so
    those aren't checked.
    """
    member = organization_context.member
    if member is None or not is_api_token_auth(auth):
        return None

    organization_ids, sso_identity_ids = get_organization_access(auth)
    if organization_ids is None:
        return None

    organization = organization_context.organization
    if organization.id in organization_ids and _meets_sso_requirement(sso_identity_ids, member):
        return None
    return TokenOrganizationRequired(organization, is_application=auth.application_id is not None)


def _meets_sso_requirement(
    sso_identity_ids: Collection[int], member: RpcOrganizationMemberSummary
) -> bool:
    """
    Whether the token was given the organization with the SSO identity the member has now.

    Unlike on the web, an owner isn't exempt while no other owner has linked SSO.
    """
    provider = access_service.get_auth_provider(member.organization_id)
    if provider is None or provider.flags.allow_unlinked:
        return True
    if member.user_id is None:
        return False
    identity = access_service.get_auth_identity_for_user(provider.id, member.user_id)
    return (
        identity is not None
        and identity.id in sso_identity_ids
        and access_service.auth_identity_is_valid(provider, identity, member)
    )
