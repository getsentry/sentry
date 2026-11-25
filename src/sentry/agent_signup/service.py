"""
POC: anonymous agent signup, following the auth.md "user claimed" flow.

An agent with no account solves a proof of work and registers. It gets a
sandbox organization owned by a placeholder user, and a pre-claim token scoped
to that organization. A human claims the organization later, either with a
device-style user code (the agent then polls for an upgraded token) or with a
high-entropy claim link (every credential issued to the agent is revoked).
"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from django.conf import settings
from django.db import router, transaction
from django.utils import timezone

from sentry import options
from sentry.agent_signup.assertion import InvalidAssertion, issue_assertion, verify_assertion
from sentry.agent_signup.constants import POST_CLAIM_SCOPES, PRE_CLAIM_SCOPES
from sentry.agent_signup.sandbox import SANDBOX_OPTION
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.locks import locks
from sentry.models.agentregistration import (
    CLAIM_ATTEMPT_MAX_TRIES,
    AgentClaimMethod,
    AgentRegistration,
    AgentRegistrationStatus,
    generate_claim_token,
    hash_secret,
)
from sentry.models.apiapplication import ApiApplication, ApiApplicationStatus
from sentry.models.apidevicecode import DEFAULT_INTERVAL, ApiDeviceCode, DeviceCodeStatus
from sentry.models.apitoken import ApiToken
from sentry.organizations.services.organization.service import organization_service
from sentry.ratelimits import backend as ratelimiter
from sentry.services.organization.model import (
    OrganizationOptions,
    OrganizationProvisioningOptions,
    PostProvisionOptions,
)
from sentry.services.organization.provisioning import organization_provisioning_service
from sentry.users.models.user import User
from sentry.users.services.user.serial import serialize_rpc_user
from sentry.utils import metrics

logger = logging.getLogger("sentry.agent_signup")

AGENT_APPLICATION_NAME = "Sentry Agent Signup"

CLAIM_INIT_HOURLY_LIMIT = 10
ASSERTION_EXCHANGE_HOURLY_LIMIT = 30
ACCESS_TOKEN_LIFETIME = timedelta(hours=1)


class AgentSignupError(Exception):
    def __init__(self, error: str, description: str, status: int = 400) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status


def ip_bucket(ip_address: str | None) -> str:
    """IPv4 addresses limit individually, IPv6 by /64."""
    try:
        address = ipaddress.ip_address(ip_address or "")
    except ValueError:
        return "unknown"
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


def ip_bucket_hash(ip_address: str | None) -> str:
    return hash_secret(f"agent-signup-ip:{ip_bucket(ip_address)}")


def get_agent_application() -> ApiApplication:
    # POC shortcut: a first-party app created on first use. Production would
    # provision this app explicitly and pin its client_id in an option.
    application = (
        ApiApplication.objects.filter(
            name=AGENT_APPLICATION_NAME, owner=None, status=ApiApplicationStatus.active
        )
        .order_by("id")
        .first()
    )
    if application is None:
        application = ApiApplication.objects.create(
            name=AGENT_APPLICATION_NAME,
            owner=None,
            redirect_uris="",
            scopes=POST_CLAIM_SCOPES,
        )
    return application


def is_agent_application(application: ApiApplication) -> bool:
    return application.owner_id is None and application.name == AGENT_APPLICATION_NAME


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def check_registration_rate_limits(ip_address: str | None) -> None:
    if ratelimiter.is_limited(
        f"agent-signup:identity:ip:{ip_bucket_hash(ip_address)}",
        limit=options.get("agent-signup.ip-hourly-limit"),
        window=3600,
    ):
        raise AgentSignupError(
            "rate_limited", "Too many registrations from this network. Retry later.", 429
        )
    if ratelimiter.is_limited(
        "agent-signup:identity:global",
        limit=options.get("agent-signup.global-hourly-limit"),
        window=3600,
    ):
        metrics.incr("agent_signup.global_limit_hit", sample_rate=1.0)
        raise AgentSignupError("rate_limited", "Anonymous signup is at capacity. Retry later.", 429)


@dataclass(frozen=True)
class IssuedRegistration:
    registration: AgentRegistration
    organization_slug: str
    identity_assertion: str = field(repr=False)
    assertion_expires: datetime
    claim_token: str = field(repr=False)


def _create_placeholder_user(suffix: str) -> User:
    # POC shortcut: one placeholder per registration with no password and an
    # undeliverable address (RFC 2606 .invalid), so the sandbox has an owner that
    # can never sign in or receive mail. Emails must be unique, hence the suffix.
    user = User.objects.create(
        username=f"agent-sandbox-{suffix}",
        name="Unclaimed agent sandbox",
        email=f"agent-sandbox-{suffix}@agents.invalid",
        is_managed=True,
    )
    user.set_unusable_password()
    user.save()
    return user


def register_anonymous_agent(ip_address: str | None) -> IssuedRegistration:
    claim_token = generate_claim_token()
    suffix = secrets.token_hex(4)
    placeholder = _create_placeholder_user(suffix)
    rpc_placeholder = serialize_rpc_user(placeholder)

    # POC shortcut: always the local/fallback cell. Production must choose a
    # region (and ask for consent to it) before creating data.
    cell_name = settings.SENTRY_LOCAL_CELL or settings.SENTRY_FALLBACK_CELL
    rpc_org = organization_provisioning_service.provision_organization_in_cell(
        cell_name=cell_name,
        provisioning_options=OrganizationProvisioningOptions(
            provision_options=OrganizationOptions(
                name=f"Agent sandbox {suffix}",
                slug=f"agent-sandbox-{suffix}",
                owner=rpc_placeholder,
                owning_user_id=placeholder.id,
                create_default_team=True,
                ip_address=ip_address,
                # POC shortcut: no ToS acceptance. The claiming human must accept.
                agree_terms=False,
            ),
            post_provision_options=PostProvisionOptions(
                getsentry_options={
                    "subscription": {"channel": 0, "type": 0},
                    "ip_address": ip_address,
                    "provisioning_user_id": placeholder.id,
                    "sender": "agent-signup",
                    "referrer": "agent-signup",
                },
                sentry_options=None,
            ),
        ),
    )
    organization_service.update_option(organization_id=rpc_org.id, key=SANDBOX_OPTION, value=True)

    with outbox_context(transaction.atomic(router.db_for_write(AgentRegistration))):
        registration = AgentRegistration.objects.create(
            organization_id=rpc_org.id,
            placeholder_user=placeholder,
            claim_token_hash=hash_secret(claim_token),
            ip_bucket=ip_bucket_hash(ip_address),
        )
    assertion, assertion_expires = issue_assertion(registration)

    metrics.incr("agent_signup.registered", sample_rate=1.0)
    logger.info(
        "agent_signup.registered",
        extra={"registration_id": registration.id, "organization_id": rpc_org.id},
    )
    return IssuedRegistration(
        registration=registration,
        organization_slug=rpc_org.slug,
        identity_assertion=assertion,
        assertion_expires=assertion_expires,
        claim_token=claim_token,
    )


def claim_link_url(claim_token: str, base_url: str) -> str:
    # POC deviation: auth.md's claim_url names the claim endpoint. Here it is a
    # link a human opens to claim directly, for agents that can't relay a code.
    return f"{base_url}/agent/claim/{claim_token}/"


def get_registration_by_claim_token(claim_token: str) -> AgentRegistration | None:
    if not isinstance(claim_token, str) or not claim_token:
        return None
    return AgentRegistration.objects.get_or_none(claim_token_hash=hash_secret(claim_token))


def _assert_claimable(registration: AgentRegistration | None) -> AgentRegistration:
    if registration is None:
        raise AgentSignupError("invalid_claim_token", "Unknown claim token.", 400)
    if registration.status == AgentRegistrationStatus.CLAIMED:
        raise AgentSignupError("already_claimed", "This sandbox has already been claimed.", 409)
    if registration.status == AgentRegistrationStatus.EXPIRED or registration.is_expired():
        raise AgentSignupError("claim_expired", "This registration has expired.", 410)
    return registration


# ---------------------------------------------------------------------------
# Claim by code (in-session, built on the device flow)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClaimAttempt:
    registration: AgentRegistration
    user_code: str
    verification_uri: str
    expires_at: datetime
    attempt_id: str
    # The claim token is rotated on every attempt; the old one stops working.
    claim_token: str = field(repr=False)


def claim_attempt_id(attempt_token: str) -> str:
    # Derived from the secret attempt token, so ids are not guessable and leak
    # nothing about how many claims exist.
    return f"cla_{hash_secret(f'claim-attempt-id:{attempt_token}')[:24]}"


def start_code_claim(claim_token: str, base_url: str) -> ClaimAttempt:
    registration = _assert_claimable(get_registration_by_claim_token(claim_token))
    if ratelimiter.is_limited(
        f"agent-signup:claim-init:{registration.id}",
        limit=CLAIM_INIT_HOURLY_LIMIT,
        window=3600,
    ):
        raise AgentSignupError("rate_limited", "Too many claim attempts. Retry later.", 429)

    attempt_token = secrets.token_urlsafe(32)
    new_claim_token = generate_claim_token()
    with transaction.atomic(router.db_for_write(AgentRegistration)):
        registration = AgentRegistration.objects.select_for_update().get(id=registration.id)
        _assert_claimable(registration)
        if not hmac.compare_digest(registration.claim_token_hash, hash_secret(claim_token)):
            # Another request rotated the token first.
            raise AgentSignupError("invalid_claim_token", "Unknown claim token.", 400)
        if registration.claim_device_code_id is not None:
            # A new attempt replaces the old one; its link and code stop working.
            ApiDeviceCode.objects.filter(id=registration.claim_device_code_id).delete()
        device = ApiDeviceCode.create_with_retry(
            application=get_agent_application(), scope_list=POST_CLAIM_SCOPES
        )
        registration.update(
            claim_device_code=device,
            claim_attempt_token_hash=hash_secret(attempt_token),
            claim_attempt_tries=0,
            claim_token_hash=hash_secret(new_claim_token),
        )

    attempt_id = claim_attempt_id(attempt_token)
    logger.info(
        "agent_signup.claim_started",
        extra={"registration_id": registration.id, "claim_attempt_id": attempt_id},
    )
    return ClaimAttempt(
        registration=registration,
        user_code=device.user_code,
        verification_uri=f"{base_url}/oauth/device/?claim={attempt_token}",
        expires_at=device.expires_at,
        attempt_id=attempt_id,
        claim_token=new_claim_token,
    )


class ClaimCodeRejected(Exception):
    """The user code does not match the claim attempt, or the attempt is unusable."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def resolve_claim_device(attempt_token: str, user_code: str) -> ApiDeviceCode:
    """
    Match a user code against the claim attempt named in the verification link.

    Each attempt allows CLAIM_ATTEMPT_MAX_TRIES wrong codes, then locks.
    """
    rejection: str | None = None
    with transaction.atomic(router.db_for_write(AgentRegistration)):
        try:
            registration: AgentRegistration | None = (
                AgentRegistration.objects.select_for_update().get(
                    claim_attempt_token_hash=hash_secret(attempt_token)
                )
            )
        except AgentRegistration.DoesNotExist:
            registration = None
        device = (
            ApiDeviceCode.objects.get_or_none(id=registration.claim_device_code_id)
            if registration is not None and registration.claim_device_code_id
            else None
        )
        if registration is None or not registration.is_pending():
            rejection = "invalid"
        elif device is None or registration.claim_attempt_tries >= CLAIM_ATTEMPT_MAX_TRIES:
            rejection = "locked"
        elif device.is_expired():
            rejection = "expired"
        elif not hmac.compare_digest(device.user_code, user_code):
            # Record the miss before rejecting; raising inside the transaction
            # would roll the counter back.
            rejection = "mismatch"
            tries = registration.claim_attempt_tries + 1
            registration.update(claim_attempt_tries=tries)
            if tries >= CLAIM_ATTEMPT_MAX_TRIES:
                device.delete()
                registration.update(claim_device_code=None)
                logger.warning(
                    "agent_signup.claim_attempt_locked",
                    extra={"registration_id": registration.id},
                )

    if rejection is not None or device is None:
        raise ClaimCodeRejected(rejection or "invalid")
    return device


def get_registration_for_claim_device(device: ApiDeviceCode) -> AgentRegistration | None:
    return AgentRegistration.objects.get_or_none(claim_device_code_id=device.id)


def get_sandbox_slug(registration: AgentRegistration) -> str | None:
    if registration.organization_id is None:
        return None
    org = organization_service.get_organization_by_id(
        id=registration.organization_id, include_projects=False, include_teams=False
    )
    return org.organization.slug if org else None


def complete_code_claim(
    device_id: int, user_id: int, approve: bool
) -> Literal["approved", "denied"]:
    """Called from device approval for codes issued by start_code_claim."""
    with transaction.atomic(router.db_for_write(ApiDeviceCode)):
        device = ApiDeviceCode.objects.select_for_update().get(id=device_id)
        if device.status != DeviceCodeStatus.PENDING or device.is_expired():
            raise AgentSignupError("invalid_code", "This code is no longer valid.")
        registration = get_registration_for_claim_device(device)
        if registration is None:
            raise AgentSignupError("invalid_code", "This code is no longer valid.")
        if not approve:
            device.update(status=DeviceCodeStatus.DENIED)
            return "denied"

    transfer_sandbox(registration, user_id, AgentClaimMethod.CODE)
    device.update(status=DeviceCodeStatus.APPROVED, user_id=user_id)
    return "approved"


# ---------------------------------------------------------------------------
# Transfer (shared by code and link claims)
# ---------------------------------------------------------------------------


def _revoke_agent_credentials(registration: AgentRegistration) -> int:
    revoked = 0
    if registration.placeholder_user_id is not None:
        revoked += ApiToken.objects.filter(user_id=registration.placeholder_user_id).count()
        for token in ApiToken.objects.filter(user_id=registration.placeholder_user_id):
            token.delete()
    return revoked


def transfer_sandbox(
    registration: AgentRegistration, user_id: int, method: AgentClaimMethod
) -> AgentRegistration:
    lock = locks.get(
        AgentRegistration.get_lock_key(registration.id), duration=30, name="agent_registration"
    )
    with lock.acquire():
        registration = _assert_claimable(AgentRegistration.objects.get(id=registration.id))
        org_id = registration.organization_id
        assert org_id is not None

        if organization_service.check_membership_by_id(organization_id=org_id, user_id=user_id):
            raise AgentSignupError("invalid_request", "You are already a member of this sandbox.")
        organization_service.add_organization_member(
            organization_id=org_id, default_org_role="member", user_id=user_id, role="owner"
        )

        # The placeholder's pre-claim token dies with it, for both claim methods.
        revoked = _revoke_agent_credentials(registration)
        placeholder_id = registration.placeholder_user_id
        if placeholder_id is not None:
            member = organization_service.check_membership_by_id(
                organization_id=org_id, user_id=placeholder_id
            )
            if member is not None:
                organization_service.delete_organization_member(
                    organization_id=org_id, organization_member_id=member.id
                )
            User.objects.filter(id=placeholder_id).update(is_active=False)

        organization_service.delete_option(organization_id=org_id, key=SANDBOX_OPTION)

        if registration.claim_device_code_id is not None and method == AgentClaimMethod.LINK:
            ApiDeviceCode.objects.filter(id=registration.claim_device_code_id).delete()

        registration.update(
            status=AgentRegistrationStatus.CLAIMED,
            claimed_by_user_id=user_id,
            claim_method=method,
            date_claimed=timezone.now(),
            claim_attempt_token_hash=None,
        )

    metrics.incr("agent_signup.claimed", sample_rate=1.0, tags={"method": method.value})
    logger.info(
        "agent_signup.claimed",
        extra={
            "registration_id": registration.id,
            "organization_id": org_id,
            "user_id": user_id,
            "method": method.value,
            "revoked_tokens": revoked,
        },
    )
    return registration


def claim_by_link(claim_token: str, user_id: int) -> AgentRegistration:
    registration = _assert_claimable(get_registration_by_claim_token(claim_token))
    return transfer_sandbox(registration, user_id, AgentClaimMethod.LINK)


# ---------------------------------------------------------------------------
# Token endpoint: claim grant polling
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClaimGrantResult:
    token: ApiToken | None = None
    error: str | None = None


def exchange_claim_grant(claim_token: str | None) -> ClaimGrantResult:
    if not claim_token:
        return ClaimGrantResult(error="invalid_request")
    registration = get_registration_by_claim_token(claim_token)
    if registration is None:
        return ClaimGrantResult(error="invalid_grant")

    if ratelimiter.is_limited(
        f"agent-signup:claim-poll:{registration.id}", limit=1, window=DEFAULT_INTERVAL - 1
    ):
        return ClaimGrantResult(error="slow_down")

    if registration.status == AgentRegistrationStatus.EXPIRED or (
        registration.status == AgentRegistrationStatus.PENDING and registration.is_expired()
    ):
        return ClaimGrantResult(error="expired_token")

    if registration.status == AgentRegistrationStatus.PENDING:
        device = (
            ApiDeviceCode.objects.get_or_none(id=registration.claim_device_code_id)
            if registration.claim_device_code_id
            else None
        )
        if device is None:
            # No live attempt: never started, replaced, or locked after too many tries.
            return ClaimGrantResult(
                error="expired_token" if registration.claim_attempt_token_hash else "invalid_grant"
            )
        if device.status == DeviceCodeStatus.DENIED:
            return ClaimGrantResult(error="access_denied")
        if device.is_expired():
            return ClaimGrantResult(error="expired_token")
        return ClaimGrantResult(error="authorization_pending")

    # Claimed.
    if registration.claim_method == AgentClaimMethod.LINK:
        # Link claims revoke the agent; it receives nothing further.
        return ClaimGrantResult(error="access_denied")

    with outbox_context(transaction.atomic(router.db_for_write(AgentRegistration))):
        registration = AgentRegistration.objects.select_for_update().get(id=registration.id)
        if registration.post_claim_token_issued or registration.claimed_by_user_id is None:
            return ClaimGrantResult(error="invalid_grant")
        token = ApiToken.objects.create(
            user_id=registration.claimed_by_user_id,
            application=get_agent_application(),
            scope_list=POST_CLAIM_SCOPES,
            scoping_organization_id=registration.organization_id,
            refresh_token=None,
        )
        registration.update(post_claim_token_issued=True)
        if registration.claim_device_code_id is not None:
            ApiDeviceCode.objects.filter(id=registration.claim_device_code_id).delete()

    metrics.incr("agent_signup.claim_token_issued", sample_rate=1.0)
    return ClaimGrantResult(token=token)


# ---------------------------------------------------------------------------
# Token endpoint: jwt-bearer exchange of the identity assertion
# ---------------------------------------------------------------------------


def exchange_identity_assertion(assertion: str | None) -> ClaimGrantResult:
    """Mint a short-lived pre-claim access token from a pending registration's assertion."""
    if not assertion:
        return ClaimGrantResult(error="invalid_request")
    try:
        registration_id = verify_assertion(assertion)
    except InvalidAssertion:
        return ClaimGrantResult(error="invalid_grant")
    registration = AgentRegistration.objects.get_or_none(registration_id=registration_id)
    # Claimed or expired registrations no longer accept their assertion.
    if (
        registration is None
        or not registration.is_pending()
        or registration.placeholder_user_id is None
        or registration.organization_id is None
    ):
        return ClaimGrantResult(error="invalid_grant")
    if ratelimiter.is_limited(
        f"agent-signup:assertion-exchange:{registration.id}",
        limit=ASSERTION_EXCHANGE_HOURLY_LIMIT,
        window=3600,
    ):
        return ClaimGrantResult(error="slow_down")

    now = timezone.now()
    with outbox_context(transaction.atomic(router.db_for_write(ApiToken))):
        for expired in ApiToken.objects.filter(
            user_id=registration.placeholder_user_id, expires_at__lte=now
        ):
            expired.delete()
        token = ApiToken.objects.create(
            user_id=registration.placeholder_user_id,
            application=get_agent_application(),
            scope_list=PRE_CLAIM_SCOPES,
            scoping_organization_id=registration.organization_id,
            expires_at=min(now + ACCESS_TOKEN_LIFETIME, registration.expires_at),
            # auth.md: no refresh tokens; the agent re-exchanges its assertion.
            refresh_token=None,
        )
    metrics.incr("agent_signup.assertion_exchanged", sample_rate=1.0)
    return ClaimGrantResult(token=token)


# ---------------------------------------------------------------------------
# Expiry
# ---------------------------------------------------------------------------


def expire_registration(registration: AgentRegistration) -> None:
    with transaction.atomic(router.db_for_write(AgentRegistration)):
        registration = AgentRegistration.objects.select_for_update().get(id=registration.id)
        if registration.status != AgentRegistrationStatus.PENDING:
            return
        registration.update(status=AgentRegistrationStatus.EXPIRED, claim_attempt_token_hash=None)

    _revoke_agent_credentials(registration)
    if registration.claim_device_code_id is not None:
        ApiDeviceCode.objects.filter(id=registration.claim_device_code_id).delete()

    if registration.organization_id is not None and registration.placeholder_user_id is not None:
        placeholder = User.objects.get(id=registration.placeholder_user_id)
        result = organization_service.delete_organization(
            organization_id=registration.organization_id, user=serialize_rpc_user(placeholder)
        )
        logger.info(
            "agent_signup.expired",
            extra={
                "registration_id": registration.id,
                "organization_id": registration.organization_id,
                "result": str(result.response_state),
            },
        )
    if registration.placeholder_user_id is not None:
        User.objects.filter(id=registration.placeholder_user_id).update(is_active=False)


def expire_registrations(now: datetime | None = None, force_ids: list[str] | None = None) -> int:
    queryset = AgentRegistration.objects.filter(status=AgentRegistrationStatus.PENDING)
    if force_ids:
        queryset = queryset.filter(registration_id__in=force_ids)
    else:
        queryset = queryset.filter(expires_at__lte=now or timezone.now())
    count = 0
    for registration in queryset[:1000]:
        expire_registration(registration)
        count += 1
    return count


def expire_claim_code(registration_id: str) -> None:
    """Test hook: make the live claim code expire now."""
    registration = AgentRegistration.objects.get(registration_id=registration_id)
    if registration.claim_device_code_id is not None:
        ApiDeviceCode.objects.filter(id=registration.claim_device_code_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
