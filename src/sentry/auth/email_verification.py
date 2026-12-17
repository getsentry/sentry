from __future__ import annotations

import binascii
import logging
import time
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.signing import BadSignature, SignatureExpired
from django.urls import reverse

from sentry import analytics
from sentry import ratelimits as ratelimiter
from sentry.analytics.events.signup_email_verification import SignupEmailVerificationSentEvent
from sentry.auth.signup_verification_code import issue_signup_code
from sentry.utils import metrics
from sentry.utils.dates import format_duration
from sentry.utils.email import MessageBuilder
from sentry.utils.hashlib import sha256_text
from sentry.utils.http import absolute_uri
from sentry.utils.signing import sign, unsign

logger = logging.getLogger("sentry.auth.email_verification")
TRUSTED_EMAIL_VERIFIED_PROVIDERS = frozenset({"github", "google"})
DEFAULT_MAX_AGE_MINUTES = 120


class SignupLinkExpired(SignatureExpired):
    def __init__(self, message: str, email: str) -> None:
        super().__init__(message)
        self.email = email


def hash_email(email: str) -> str:
    """One-way hash for logging and analytics. Not the same hash used for rollout group assignment."""
    return sha256_text(email.lower()).hexdigest()


def is_email_verified_by_trusted_provider(provider_key: str, identity: Mapping[str, Any]) -> bool:
    """If True: the provider's email_verified claim can be trusted, and they certify that the email is verified.
    If False: the identity requires our own verification step.

    Expects a freshly built identity, where email_verified has been normalized to a
    bool (see normalize_email_verified). The strict `is True` check does not handle
    legacy persisted values, which may be the string "true".
    """
    return (
        provider_key in TRUSTED_EMAIL_VERIFIED_PROVIDERS and identity.get("email_verified") is True
    )


def is_verification_send_rate_limited(email: str, email_hash: str | None = None) -> bool:
    """Throttle verification email sends per email address, across all signup methods.

    Pass email_hash if the caller has already hashed the email, to avoid re-hashing it.
    """
    email_hash = email_hash or hash_email(email)
    return ratelimiter.backend.is_limited(
        f"signup-verify-send:email:{email_hash}", limit=5, window=300
    )


def send_signup_verification_email(
    email: str,
    url_name: str,
    max_age_minutes: int = DEFAULT_MAX_AGE_MINUTES,
    record_analytics: bool = False,
    email_hash: str | None = None,
) -> None:
    """
    Send a verification email for signup flows.

    Signs {email, expires_at} into a URL-safe blob and emails the link.
    Pure send function — callers are responsible for session state
    (setting request.session[PENDING_VERIFICATION_SESSION_KEY])

    url_name controls which verification endpoint the link points to,
    allowing different signup methods to have their own completion logic.

    The record_analytics arg is temporary, only needed while we run the email+pword experiment.

    Pass email_hash if the caller has already hashed the email, to avoid re-hashing it.
    """
    payload = {
        "email": email,
        "expires_at": time.time() + (max_age_minutes * 60),
    }
    signed_data = sign(salt=settings.SIGNUP_VERIFICATION_EMAIL_SALT, **payload)

    url = absolute_uri(reverse(url_name, args=[signed_data]))

    context = {
        "confirm_email": email,
        "url": url,
        "is_new_user": True,
        "expiry_text": format_duration(max_age_minutes, floor_to_largest_unit=False),
    }

    msg = MessageBuilder(
        subject=f"{settings.EMAIL_SUBJECT_PREFIX}Confirm Email",
        template="sentry/emails/confirm_email.txt",
        html_template="sentry/emails/confirm_email.html",
        type="user.confirm_email",
        context=context,
    )
    msg.send_async([email])

    email_hash = email_hash or hash_email(email)
    logger.info(
        "signup_verification.sent",
        extra={
            "email_hash": email_hash,
            "signup_method": url_name,
        },
    )
    if record_analytics:
        analytics.record(
            SignupEmailVerificationSentEvent(email_hash=email_hash, signup_method=url_name)
        )


def send_signup_verification_code_email(
    email: str,
    signup_method: str,
    max_age_minutes: int = DEFAULT_MAX_AGE_MINUTES,
    email_hash: str | None = None,
) -> str:
    """
    Send a signup verification email with a code and no link, and return the
    verification id the code was issued for.

    For signups without the browser session that a link needs, such as from
    the CLI. The caller hands the verification id to whoever finishes the
    signup, who checks the code with check_signup_code.
    """
    issued = issue_signup_code(email, ttl=timedelta(minutes=max_age_minutes))

    msg = MessageBuilder(
        subject=f"{settings.EMAIL_SUBJECT_PREFIX}Your verification code",
        template="sentry/emails/signup_verification_code.txt",
        html_template="sentry/emails/signup_verification_code.html",
        type="user.confirm_email",
        context={
            "confirm_email": email,
            "code": issued.code,
            "expiry_text": format_duration(max_age_minutes, floor_to_largest_unit=False),
        },
    )
    msg.send_async([email])

    email_hash = email_hash or hash_email(email)
    logger.info(
        "signup_verification.sent",
        extra={
            "email_hash": email_hash,
            "signup_method": signup_method,
            "verification_method": "code",
        },
    )
    metrics.incr(
        "signup_verification.code",
        tags={"result": "sent", "signup_method": signup_method},
        sample_rate=1.0,
        skip_internal=False,
    )
    analytics.record(
        SignupEmailVerificationSentEvent(
            email_hash=email_hash, signup_method=signup_method, verification_method="code"
        )
    )
    return issued.verification_id


def verify_signup_link(signed_data: str) -> dict[str, Any]:
    """
    Verify and decode a signup verification link.

    Returns the decoded payload dict with keys: email, expires_at.

    Because expiration varies by signup method, the send side embeds
    expires_at in the signed payload and we check it here rather than
    using TimestampSigner's max_age.

    Session binding is the caller's responsibility — compare
    payload["email"] against request.session[PENDING_VERIFICATION_SESSION_KEY].

    Raises BadSignature if tampered, SignupLinkExpired (a SignatureExpired
    subclass) if past expires_at.
    """
    try:
        payload = unsign(signed_data, salt=settings.SIGNUP_VERIFICATION_EMAIL_SALT, max_age=None)
    except binascii.Error as e:
        raise BadSignature("Malformed verification link") from e
    if time.time() > payload["expires_at"]:
        raise SignupLinkExpired("Verification link expired", email=payload["email"])
    return payload
