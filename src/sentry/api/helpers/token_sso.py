"""
SSO rules for tokens that act as a user.

Issuing a token records the SSO identities its user has signed in with. Tokens issued
after `auth.token-sso.legacy-max-id` only reach organizations that require SSO through
one of those identities. Older tokens carry no record, so organizations rely on SSO
being checked when the token is issued.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TypedDict

from django.http.request import HttpRequest

from sentry import options
from sentry.api.exceptions import (
    SsoRequired,
    TokenAuthorizationRequired,
    TokenReplacementRequired,
    get_sso_login_url,
)
from sentry.auth.services.access.service import access_service
from sentry.auth.services.auth import AuthenticatedToken
from sentry.models.apiapplication import ApiApplication
from sentry.models.apitoken import ApiToken, is_api_token_auth
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import (
    RpcOrganization,
    RpcOrganizationMemberSummary,
    RpcUserOrganizationContext,
)
from sentry.users.services.user.service import user_service
from sentry.utils import metrics
from sentry.utils.auth import has_completed_sso

logger = logging.getLogger(__name__)


class TokenIssuanceFlow(StrEnum):
    PERSONAL_TOKEN = "personal-token"
    OAUTH = "oauth"
    SETUP_WIZARD = "setup-wizard"
    AGENT_HANDOFF = "agent-handoff"


# Listed in `auth.token-sso.enforced-flows` to reject older personal tokens, and tokens that
# aren't authorized for an organization. They aren't ways to issue a token, so they stay out
# of TokenIssuanceFlow.
TOKEN_REPLACEMENT_FLOW = "token-replacement"
TOKEN_AUTHORIZATION_FLOW = "token-authorization"


@dataclass(frozen=True)
class OrganizationSso:
    """An organization that requires SSO, and whether this session has completed it."""

    organization: RpcOrganization
    login_url: str
    is_complete: bool
    # The user's SSO identity for the organization, unless it's missing or no longer valid.
    identity_id: int | None
    # Whether the user can access the organization without SSO on the web, for now.
    is_exempt: bool
    # Whether the token can be issued anyway, without access to this organization.
    can_skip: bool = False


def is_token_authorization_enforced() -> bool:
    """Whether new tokens only reach the organizations requiring SSO they're authorized for."""
    enforced_flows = options.get("auth.token-sso.enforced-flows")
    legacy_max_id = options.get("auth.token-sso.legacy-max-id")
    return TOKEN_AUTHORIZATION_FLOW in enforced_flows and legacy_max_id >= 0


def get_organizations_requiring_sso(
    request: HttpRequest,
    user_id: int,
    organization_id: str | int | None = None,
    *,
    allow_owner_exception: bool = True,
) -> list[OrganizationSso]:
    """
    Return each organization the token could reach that requires SSO from this user.

    Pass `organization_id` when the token is limited to one organization. An owner can skip
    SSO on the web while no other owner has linked it, but a user token can't, so pass
    `allow_owner_exception=False` when the token needs authorization.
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
        if provider.flags.allow_unlinked:
            continue

        context = organization_service.get_access_context(
            organization_id=provider.organization_id, user_id=user_id
        )
        if context is None or context.member is None:
            continue

        sso_state = access_service.query_sso_state(
            organization_id=provider.organization_id, is_super_user=False, member=context.member
        )
        if sso_state.is_required or not allow_owner_exception:
            is_complete = sso_state.is_valid and has_completed_sso(
                request, provider.organization_id
            )
            identity = access_service.get_auth_identity_for_user(provider.id, user_id)
            requiring_sso.append(
                OrganizationSso(
                    organization=context.organization,
                    login_url=get_sso_login_url(
                        context.organization, request, link_identity=not sso_state.is_required
                    ),
                    is_complete=is_complete,
                    identity_id=identity.id if identity and sso_state.is_valid else None,
                    is_exempt=not sso_state.is_required,
                )
            )

    return requiring_sso


def get_organization_needing_sso(
    request: HttpRequest,
    user_id: int,
    organization_id: str | int | None = None,
    *,
    allow_owner_exception: bool = True,
) -> RpcOrganization | None:
    """Return the first organization the token could reach whose SSO isn't completed."""
    requiring_sso = get_organizations_requiring_sso(
        request, user_id, organization_id, allow_owner_exception=allow_owner_exception
    )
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
    token_needs_authorization = (
        # The wizard issues an organization token, which SSO doesn't limit.
        flow != TokenIssuanceFlow.SETUP_WIZARD and is_token_authorization_enforced()
    )
    if token_needs_authorization and organization_id is None:
        # The token won't reach the organizations whose SSO the user skipped.
        return None

    enforced = flow in options.get("auth.token-sso.enforced-flows")
    try:
        organization = get_organization_needing_sso(
            request,
            user_id,
            organization_id,
            allow_owner_exception=not token_needs_authorization,
        )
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


def get_sso_for_consent(
    request: HttpRequest, user_id: int, application: ApiApplication
) -> list[OrganizationSso]:
    """The organizations to show SSO for before approving an application, once enforced."""
    if TokenIssuanceFlow.OAUTH not in options.get("auth.token-sso.enforced-flows"):
        return []
    needs_authorization = is_token_authorization_enforced()
    can_skip = needs_authorization and not application.requires_org_level_access
    return [
        replace(sso, can_skip=can_skip)
        for sso in get_organizations_requiring_sso(
            request, user_id, allow_owner_exception=not needs_authorization
        )
    ]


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


def get_session_sso_identity_ids(request: HttpRequest, user_id: int) -> list[int]:
    """The user's SSO identities this session signed in with, which authorize a new token."""
    identities = AuthIdentity.objects.filter(user_id=user_id).select_related("auth_provider")
    return sorted(
        identity.id
        for identity in identities
        if has_completed_sso(request, identity.auth_provider.organization_id)
    )


def get_required_sso_identity_ids(user_id: int, organization_id: int) -> list[int]:
    """
    Like `get_session_sso_identity_ids` for a token issued without a session, when an earlier
    request already required SSO for the organization.
    """
    provider = access_service.get_auth_provider(organization_id)
    if provider is None or provider.flags.allow_unlinked:
        return []
    identity = access_service.get_auth_identity_for_user(provider.id, user_id)
    return [identity.id] if identity is not None else []


def is_in_replacement_range(token_id: int, application_id: int | None) -> bool:
    """
    Whether this is a personal token in the configured ID range.

    The range covers tokens issued before issuance required SSO. Token IDs are the only
    creation order that is available in every silo.
    """
    min_id = options.get("auth.token-sso.replace-min-id")
    max_id = options.get("auth.token-sso.replace-max-id")
    if not min_id or not max_id or application_id is not None:
        return False
    return min_id <= token_id <= max_id


def is_token_replacement_enforced() -> bool:
    return TOKEN_REPLACEMENT_FLOW in options.get("auth.token-sso.enforced-flows")


def must_replace_token(token: ApiToken) -> bool:
    """Whether organizations that require SSO reject the token until it's replaced."""
    return is_token_replacement_enforced() and is_in_replacement_range(
        token.id, token.application_id
    )


def needs_token_replacement(auth: object, organization_id: int) -> bool:
    """
    Whether the organization requires SSO and `auth` is in the replacement range.

    Until `TOKEN_REPLACEMENT_FLOW` is enforced, this only records the tokens it would
    reject and returns False.
    """
    # Building the token can query the database, so skip it when no range is configured.
    if not options.get("auth.token-sso.replace-max-id") or not is_api_token_auth(auth):
        return False

    token = AuthenticatedToken.from_token(auth)
    if token is None or token.entity_id is None:
        return False
    if not is_in_replacement_range(token.entity_id, token.application_id):
        return False

    provider = access_service.get_auth_provider(organization_id)
    if provider is None or provider.flags.allow_unlinked:
        return False

    enforced = is_token_replacement_enforced()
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


def needs_token_authorization(auth: object, member: RpcOrganizationMemberSummary) -> bool:
    """
    Whether the member's organization requires SSO and `auth` is a user token that isn't
    authorized for it, or whose SSO identity is no longer valid.

    For legacy tokens, and until `TOKEN_AUTHORIZATION_FLOW` is enforced, this only records
    the tokens it would reject and returns False.
    """
    legacy_max_id = options.get("auth.token-sso.legacy-max-id")
    if legacy_max_id < 0 or not is_api_token_auth(auth):
        return False

    token = AuthenticatedToken.from_token(auth)
    if token is None or token.entity_id is None:
        return False

    provider = access_service.get_auth_provider(member.organization_id)
    if provider is None or provider.flags.allow_unlinked:
        return False

    identity = (
        access_service.get_auth_identity_for_user(provider.id, member.user_id)
        if member.user_id is not None
        else None
    )
    if (
        identity is not None
        and identity.id in token.sso_identity_ids
        and access_service.auth_identity_is_valid(provider, identity, member)
    ):
        return False

    legacy = token.entity_id <= legacy_max_id
    enforced = is_token_authorization_enforced() and not legacy
    metrics.incr("token_sso.authorization_required", tags={"enforced": enforced, "legacy": legacy})
    logger.info(
        "token-sso.authorization-required",
        extra={
            "enforced": enforced,
            "legacy": legacy,
            "token_id": token.entity_id,
            "organization_id": member.organization_id,
        },
    )
    return enforced


def has_token_sso_rules() -> bool:
    """Whether `get_token_sso_error` can reject or record any token."""
    return options.get("auth.token-sso.legacy-max-id") >= 0 or bool(
        options.get("auth.token-sso.replace-max-id")
    )


def get_token_sso_error(
    auth: object, organization_context: RpcUserOrganizationContext
) -> SsoRequired | None:
    """Return why the organization's SSO rules reject the user token, if they do."""
    organization = organization_context.organization
    if needs_token_replacement(auth, organization.id):
        return TokenReplacementRequired(organization)
    member = organization_context.member
    if member is not None and needs_token_authorization(auth, member):
        token = AuthenticatedToken.from_token(auth)
        return TokenAuthorizationRequired(
            organization,
            is_application=token is not None and token.application_id is not None,
        )
    return None


class TokenSsoStatus(StrEnum):
    """Whether a user token can access an organization that requires SSO, most access first."""

    AUTHORIZED = "authorized"
    # It can for now, because it's exempt or authorization isn't enforced yet.
    LEGACY = "legacy"
    UNAUTHORIZED = "unauthorized"
    # It can't, and authorizing it isn't allowed.
    REPLACE = "replace"


def can_authorize_tokens() -> bool:
    """
    Whether people see which organizations their tokens can access. This starts before
    authorization is enforced, so that they can authorize tokens in time.
    """
    return options.get("auth.token-sso.legacy-max-id") >= 0 or is_token_replacement_enforced()


def get_token_sso_status(token: ApiToken, sso: OrganizationSso) -> TokenSsoStatus:
    if must_replace_token(token):
        return TokenSsoStatus.REPLACE
    if sso.identity_id in token.sso_identity_ids:
        return TokenSsoStatus.AUTHORIZED
    if is_token_authorization_enforced() and token.id > options.get("auth.token-sso.legacy-max-id"):
        return TokenSsoStatus.UNAUTHORIZED
    return TokenSsoStatus.LEGACY


class TokenSsoResponse(TypedDict):
    """An organization that requires SSO, and whether a token can access it."""

    id: str
    slug: str
    name: str
    status: TokenSsoStatus


def serialize_token_sso(sso: OrganizationSso, status: TokenSsoStatus) -> TokenSsoResponse:
    return {
        "id": str(sso.organization.id),
        "slug": sso.organization.slug,
        "name": sso.organization.name,
        "status": status,
    }
