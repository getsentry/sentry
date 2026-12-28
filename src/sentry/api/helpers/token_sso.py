"""
SSO rules for tokens that act as a user.

A user token carries no record of how it was created, so organizations that require
SSO rely on it being checked when the token is issued.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum

from django.http.request import HttpRequest

from sentry import options
from sentry.api.exceptions import SsoRequired, TokenReplacementRequired, get_sso_login_url
from sentry.auth.services.access.service import access_service
from sentry.auth.services.auth import AuthenticatedToken
from sentry.models.apiapplication import ApiApplication
from sentry.models.apitoken import is_api_token_auth
from sentry.models.authprovider import AuthProvider
from sentry.models.organization import Organization
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.users.services.user.service import user_service
from sentry.utils import metrics
from sentry.utils.auth import has_completed_sso

logger = logging.getLogger(__name__)


class TokenIssuanceFlow(StrEnum):
    PERSONAL_TOKEN = "personal-token"
    OAUTH = "oauth"
    SETUP_WIZARD = "setup-wizard"
    AGENT_HANDOFF = "agent-handoff"


# Listed in `auth.token-sso.enforced-flows` to reject older personal tokens. It isn't a way
# to issue a token, so it stays out of TokenIssuanceFlow.
TOKEN_REPLACEMENT_FLOW = "token-replacement"


@dataclass(frozen=True)
class OrganizationSso:
    """An organization that requires SSO, and whether this session has completed it."""

    organization: RpcOrganization
    login_url: str
    is_complete: bool


def get_organizations_requiring_sso(
    request: HttpRequest, user_id: int, organization_id: str | int | None = None
) -> list[OrganizationSso]:
    """
    Return each organization the token could reach that requires SSO from this user.

    Pass `organization_id` when the token is limited to one organization.
    """
    organizations = user_service.get_organizations(user_id=user_id, only_visible=True)
    organization_ids = [
        organization.id
        for organization in organizations
        if organization_id is None or str(organization.id) == str(organization_id)
    ]
    requiring_sso = []
    providers = AuthProvider.objects.filter(organization_id__in=organization_ids)
    for provider in providers.order_by("organization_id"):
        context = organization_service.get_access_context(
            organization_id=provider.organization_id, user_id=user_id
        )
        if context is None or context.member is None:
            continue

        sso_state = access_service.query_sso_state(
            organization_id=provider.organization_id, is_super_user=False, member=context.member
        )
        if sso_state.is_required:
            is_complete = sso_state.is_valid and has_completed_sso(
                request, provider.organization_id
            )
            requiring_sso.append(
                OrganizationSso(
                    organization=context.organization,
                    login_url=get_sso_login_url(context.organization, request),
                    is_complete=is_complete,
                )
            )

    return requiring_sso


def get_organization_needing_sso(
    request: HttpRequest, user_id: int, organization_id: str | int | None = None
) -> RpcOrganization | None:
    """Return the first organization the token could reach whose SSO isn't completed."""
    requiring_sso = get_organizations_requiring_sso(request, user_id, organization_id)
    return next((sso.organization for sso in requiring_sso if not sso.is_complete), None)


def session_needs_sso(
    request: HttpRequest,
    user_id: int,
    flow: TokenIssuanceFlow,
    organization_id: str | int | None = None,
) -> RpcOrganization | None:
    """
    Like `get_organization_needing_sso`, but only reports an organization once `flow` is
    enforced. Until then it records what would have been blocked and never fails.
    """
    enforced = flow in options.get("auth.token-sso.enforced-flows")
    try:
        organization = get_organization_needing_sso(request, user_id, organization_id)
    except Exception:
        if enforced:
            raise
        logger.exception("token-sso.check-failed", extra={"flow": flow.value})
        return None

    if organization is None:
        return None

    metrics.incr("token_sso.needs_sso", tags={"flow": flow.value, "enforced": enforced})
    logger.info(
        "token-sso.needs-sso",
        extra={
            "flow": flow.value,
            "enforced": enforced,
            "organization_id": organization.id,
            "user_id": user_id,
        },
    )
    return organization if enforced else None


def require_sso_to_issue_token(
    request: HttpRequest,
    user_id: int,
    flow: TokenIssuanceFlow,
    organization_id: str | int | None = None,
) -> None:
    organization = session_needs_sso(request, user_id, flow, organization_id)
    if organization is not None:
        raise SsoRequired(organization=organization, request=request)


def get_sso_for_consent(request: HttpRequest, user_id: int) -> list[OrganizationSso]:
    """The organizations to show SSO for before approving an application, once enforced."""
    if TokenIssuanceFlow.OAUTH not in options.get("auth.token-sso.enforced-flows"):
        return []
    return get_organizations_requiring_sso(request, user_id)


def require_sso_to_approve_application(
    request: HttpRequest,
    user_id: int,
    application: ApiApplication,
    selected_organization_id: str | None,
) -> None:
    if not application.requires_org_level_access:
        require_sso_to_issue_token(request, user_id, TokenIssuanceFlow.OAUTH)
    elif selected_organization_id:
        # Approval rejects a missing or inaccessible selection.
        require_sso_to_issue_token(
            request, user_id, TokenIssuanceFlow.OAUTH, selected_organization_id
        )


def needs_token_replacement(auth: object, organization_id: int) -> bool:
    """
    Whether the organization requires SSO and `auth` is a personal token in the configured
    ID range.

    The range covers tokens issued before issuance required SSO. Token IDs are the only
    creation order that is available in every silo.

    Until `TOKEN_REPLACEMENT_FLOW` is enforced, this only records the tokens it would
    reject and returns False.
    """
    min_id = options.get("auth.token-sso.replace-min-id")
    max_id = options.get("auth.token-sso.replace-max-id")
    if not min_id or not max_id or not is_api_token_auth(auth):
        return False

    token = AuthenticatedToken.from_token(auth)
    if token is None or token.entity_id is None or token.application_id is not None:
        return False
    if not min_id <= token.entity_id <= max_id:
        return False

    provider = access_service.get_auth_provider(organization_id)
    if provider is None or provider.flags.allow_unlinked:
        return False

    enforced = TOKEN_REPLACEMENT_FLOW in options.get("auth.token-sso.enforced-flows")
    metrics.incr("token_sso.replacement_required", tags={"enforced": enforced})
    logger.info(
        "token-sso.replacement-required",
        extra={
            "enforced": enforced,
            "token_id": token.entity_id,
            "organization_id": organization_id,
        },
    )
    return enforced


def require_token_replacement(auth: object, organization: RpcOrganization | Organization) -> None:
    if needs_token_replacement(auth, organization.id):
        raise TokenReplacementRequired(organization)
