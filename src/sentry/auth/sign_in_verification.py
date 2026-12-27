"""
Email verification for password sign-ins from a browser the account has not used before.

A browser becomes known once someone proves in it that they can read the account's
primary email. It then keeps a signed cookie, so it is asked once. IP addresses are
shown in the email but never decide whether to ask: they change for people who travel
or use a VPN, and a matching address or region does not show who is signing in.

The pending sign-in lives in the session, which the browser can read and replay. It
holds only a keyed hash of the code, and attempts are counted on the server.
"""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from time import time
from typing import TypedDict
from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, get_random_string, salted_hmac
from rest_framework.request import Request

from sentry import ratelimits as ratelimiter
from sentry.demo_mode.utils import is_demo_user
from sentry.options.rollout import in_rollout_group
from sentry.users.models.user import User
from sentry.utils import metrics
from sentry.utils.email import MessageBuilder
from sentry.utils.geo import geo_by_addr
from sentry.utils.http import absolute_uri

logger = logging.getLogger("sentry.auth.sign_in_verification")

ROLLOUT_RATE_OPTION = "auth.sign-in-verification.rollout-rate"

KNOWN_BROWSER_MAX_AGE = timedelta(days=365)

CODE_LENGTH = 8
CODE_MAX_AGE = timedelta(minutes=15)
MAX_ATTEMPTS_PER_CODE = 5
MAX_CODES_PER_HOUR = 10

PENDING_SESSION_KEY = "_pending_sign_in_verification"


class PendingSignIn(TypedDict):
    id: str
    user_id: int
    created_at: float
    code_hash: str
    org_slug: str | None


class TooManyCodesSent(Exception):
    pass


class TooManyAttempts(Exception):
    pass


def record_result(result: str) -> None:
    metrics.incr(
        "auth.sign_in_verification",
        tags={"result": result},
        skip_internal=True,
        sample_rate=1.0,
    )


def _known_browser_cookie(user: User) -> str:
    # One cookie per account, so people who switch accounts are not asked each time.
    return f"sentry-known-browser-{user.id}"


def remember_browser(response: HttpResponseBase, user: User) -> None:
    """Call only after the person has proved that they can read the account's primary email."""
    response.set_signed_cookie(
        _known_browser_cookie(user),
        # Changes with the password, so a password change forgets every browser.
        user.get_session_auth_hash(),
        max_age=KNOWN_BROWSER_MAX_AGE,
        domain=settings.SESSION_COOKIE_DOMAIN,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )


def is_unknown_browser(request: HttpRequest | Request, user: User) -> bool:
    """Whether the account is in the rollout and has not been verified in this browser."""
    if not in_rollout_group(ROLLOUT_RATE_OPTION, user.id) or is_demo_user(user):
        return False

    remembered = request.get_signed_cookie(
        _known_browser_cookie(user), default=None, max_age=KNOWN_BROWSER_MAX_AGE
    )
    return remembered is None or not constant_time_compare(remembered, user.get_session_auth_hash())


def is_verification_required(request: HttpRequest | Request, user: User) -> bool:
    """Whether a correct password must be followed by an emailed code."""
    if not is_unknown_browser(request, user):
        return False
    if user.has_2fa():
        return False
    if not user.email:
        # There is nowhere to send a code, so asking would lock the account out for good.
        record_result("no_email")
        return False
    return True


def _hash_code(pending_id: str, user: User, code: str) -> str:
    # Covers the password hash, so a password change also cancels codes already sent.
    return salted_hmac(
        "sentry.auth.sign_in_verification",
        f"{pending_id}:{user.get_session_auth_hash()}:{code}",
        algorithm="sha256",
    ).hexdigest()


def start_verification(request: HttpRequest | Request, user: User, org_slug: str | None) -> None:
    """Email a new code and hold the sign-in in the session until the code comes back."""
    if ratelimiter.backend.is_limited(
        f"auth:sign-in-verification:send:{user.id}", limit=MAX_CODES_PER_HOUR, window=60 * 60
    ):
        record_result("send_rate_limited")
        raise TooManyCodesSent

    code = get_random_string(CODE_LENGTH, "0123456789")
    pending_id = secrets.token_hex(16)
    request.session[PENDING_SESSION_KEY] = PendingSignIn(
        id=pending_id,
        user_id=user.id,
        created_at=time(),
        code_hash=_hash_code(pending_id, user, code),
        org_slug=org_slug,
    )
    _send_code(user, code, request.META["REMOTE_ADDR"])

    record_result("sent")
    logger.info(
        "sign-in-verification.sent",
        extra={"user_id": user.id, "ip_address": request.META["REMOTE_ADDR"]},
    )


def get_pending_sign_in(request: Request) -> tuple[User, PendingSignIn] | None:
    pending: PendingSignIn | None = request.session.get(PENDING_SESSION_KEY)
    if pending is None or pending["created_at"] < time() - CODE_MAX_AGE.total_seconds():
        return None

    user = User.objects.get_or_none(id=pending["user_id"], is_suspended=False)
    return (user, pending) if user is not None else None


def check_code(request: Request, user: User, pending: PendingSignIn, code: str) -> bool:
    """Count an attempt and check the code. A correct code ends the pending sign-in."""
    if ratelimiter.backend.is_limited(
        f"auth:sign-in-verification:attempt:{pending['id']}",
        limit=MAX_ATTEMPTS_PER_CODE,
        window=int(CODE_MAX_AGE.total_seconds()),
    ):
        record_result("attempts_rate_limited")
        raise TooManyAttempts

    if not constant_time_compare(pending["code_hash"], _hash_code(pending["id"], user, code)):
        record_result("incorrect")
        return False

    del request.session[PENDING_SESSION_KEY]
    record_result("verified")
    return True


def _send_code(user: User, code: str, ip_address: str) -> None:
    try:
        geo = geo_by_addr(ip_address)
    except Exception:
        # Some addresses have no country or location. The email is still useful without it.
        geo = None

    recover_query = urlencode({"email": user.email})
    message = MessageBuilder(
        subject=f"{settings.EMAIL_SUBJECT_PREFIX}Your sign-in code",
        template="sentry/emails/sign-in-verification.txt",
        html_template="sentry/emails/sign-in-verification.html",
        type="user.sign-in-verification",
        context={
            "code": code,
            "minutes_valid": int(CODE_MAX_AGE.total_seconds() // 60),
            "email": user.email,
            "ip_address": ip_address,
            "geo": geo,
            "datetime": timezone.now(),
            "recover_url": absolute_uri(f"{reverse('sentry-account-recover')}?{recover_query}"),
        },
    )
    message.send_async([user.email])
