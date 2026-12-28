"""Limits a user token to the organizations its user chose."""

from __future__ import annotations

from django.http import HttpRequest
from rest_framework.request import Request

from sentry import options
from sentry.api.exceptions import TokenOrganizationRequired, ViewerContextOrganizationMismatch
from sentry.models.apitoken import is_api_token_auth
from sentry.organizations.services.organization.model import RpcUserOrganizationContext


def get_token_organization_ids(auth: object) -> list[int] | None:
    """The organizations the token is limited to, or None when it isn't limited."""
    if not is_api_token_auth(auth):
        return None
    return auth.organization_ids


def get_viewer_context_organization_id(request: HttpRequest | Request) -> int | None:
    """
    The organization that a service, such as Seer, works in for the user. None when the request
    isn't from a service, or the service didn't name an organization.

    The service's request doesn't say which token started its work, so it can't be checked
    against that token's organizations. The token had access to this one.
    """
    organization_id = getattr(request, "viewer_context_organization_id", None)
    if organization_id is None or not options.get("api.token-organizations.enabled"):
        return None
    return organization_id


def get_request_organization_ids(request: HttpRequest | Request) -> list[int] | None:
    """The organizations the request is limited to, or None when it isn't limited."""
    organization_id = get_viewer_context_organization_id(request)
    if organization_id is not None:
        return [organization_id]
    return get_token_organization_ids(getattr(request, "auth", None))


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
    if organization_context.member is None or not is_api_token_auth(auth):
        return None

    organization = organization_context.organization
    organization_ids = get_token_organization_ids(auth)
    if organization_ids is None or organization.id in organization_ids:
        return None
    return TokenOrganizationRequired(organization, is_application=auth.application_id is not None)
