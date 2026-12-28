"""Limits a user token to the organizations its user chose."""

from __future__ import annotations

from sentry.api.exceptions import TokenOrganizationRequired
from sentry.models.apitoken import is_api_token_auth
from sentry.organizations.services.organization.model import RpcUserOrganizationContext


def get_token_organization_ids(auth: object) -> list[int] | None:
    """The organizations the token is limited to, or None when it isn't limited."""
    if not is_api_token_auth(auth):
        return None
    return auth.organization_ids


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
