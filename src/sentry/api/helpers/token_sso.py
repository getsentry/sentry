"""
SSO rules for tokens that act as a user.

A user token carries no record of how it was created, so organizations that require
SSO rely on it being checked when the token is issued.
"""

from __future__ import annotations

import logging
from enum import StrEnum

from django.http.request import HttpRequest

from sentry import options
from sentry.api.exceptions import SsoRequired, TokenReplacementRequired
from sentry.auth.services.access.service import access_service
from sentry.auth.services.auth import AuthenticatedToken
from sentry.models.apiapplication import ApiApplication
from sentry.models.apitoken import is_api_token_auth
from sentry.models.authprovider import AuthProvider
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


def get_organization_needing_sso(
    request: HttpRequest, user_id: int, organization_id: str | int | None = None
) -> RpcOrganization | None:
    """
    Return an organization the token could reach whose SSO this session hasn't completed.

    Pass `organization_id` when the token is limited to one organization.
    """
    organizations = user_service.get_organizations(user_id=user_id, only_visible=True)
    organization_ids = [
        organization.id
        for organization in organizations
        if organization_id is None or str(organization.id) == str(organization_id)
    ]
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
        if sso_state.is_required and not (
            sso_state.is_valid and has_completed_sso(request, provider.organization_id)
        ):
            return context.organization

    return None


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

    metrics.incr("token_sso.replacement_required")
    logger.info(
        "token-sso.replacement-required",
        extra={"token_id": token.entity_id, "organization_id": organization_id},
    )
    return True


def require_token_replacement(auth: object, organization_id: int) -> None:
    if needs_token_replacement(auth, organization_id):
        raise TokenReplacementRequired()
