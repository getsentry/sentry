"""
Email verification for password sign-ins from a browser not yet verified for the account.

A browser becomes known once someone proves in it that they can read the account's
primary email. It then keeps a signed cookie, so it is asked once. IP addresses are
shown in the email but never decide whether to ask: they change for people who travel
or use a VPN, and a matching address or region does not show who is signing in.

The pending sign-in lives in the session, which the browser can read and replay. It
holds only a keyed hash of the code, and attempts are counted on the server.
"""

from __future__ import annotations

import contextlib
import logging
import secrets
from datetime import timedelta
from time import time
from typing import TypedDict

from django.conf import settings
from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, get_random_string, salted_hmac
from redis.exceptions import RedisError
from rediscluster.exceptions import RedisClusterException
from rest_framework.request import Request
from sentry_redis_tools.clients import RedisCluster, StrictRedis

from sentry.demo_mode.utils import is_demo_user
from sentry.options.rollout import in_rollout_group
from sentry.users.models.user import User
from sentry.utils import metrics, redis
from sentry.utils.email import MessageBuilder, is_smtp_enabled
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


class VerificationUnavailable(Exception):
    """A code could not be sent or checked, for example while Redis or email is down."""


def _record_result(
    request: HttpRequest | Request,
    user: User | None,
    result: str,
    error: Exception | None = None,
) -> None:
    metrics.incr(
        "auth.sign_in_verification",
        tags={"result": result},
        skip_internal=True,
        sample_rate=1.0,
    )
    logger.info(
        "sign-in-verification.result",
        extra={
            "result": result,
            "user_id": user.id if user else None,
            "ip_address": request.META["REMOTE_ADDR"],
            # Only the type: the traceback of a failed send holds the code.
            "error": type(error).__name__ if error else None,
        },
    )


def _redis_client() -> RedisCluster[str] | StrictRedis[str]:
    return redis.redis_clusters.get(settings.SENTRY_RATE_LIMIT_REDIS_CLUSTER)


def _count(key: str, max_age: timedelta) -> int:
    """Count a use of the key. Raises when the count is unknown, so callers can refuse."""
    pipe = _redis_client().pipeline()
    pipe.incr(key)
    pipe.expire(key, int(max_age.total_seconds()))
    return pipe.execute()[0]


def _codes_sent_key(user: User) -> str:
    return f"sign-in-verification:sent:{user.id}:{int(time() // 3600)}"


def _known_browser_cookie(user: User) -> str:
    # One cookie per account, so people who switch accounts are not asked each time.
    return f"sentry-known-browser-{user.id}"


def _password_changed_at(user: User) -> str:
    # Read the saved value. When Django upgrades an old password hash at sign-in, it calls
    # set_password, which moves this field on the instance, but saves only the hash.
    changed_at = User.objects.values_list("last_password_change", flat=True).get(id=user.id)
    return changed_at.isoformat() if changed_at else "never"


def remember_browser(response: HttpResponseBase, user: User) -> None:
    """Call only after the person has proved that they can read the account's primary email."""
    response.set_signed_cookie(
        _known_browser_cookie(user),
        # A password change forgets every browser.
        _password_changed_at(user),
        max_age=KNOWN_BROWSER_MAX_AGE,
        domain=settings.SESSION_COOKIE_DOMAIN,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )
    # Someone else may have used up the codes, so don't hold up the owner's other browsers.
    with contextlib.suppress(RedisError, RedisClusterException):
        _redis_client().delete(_codes_sent_key(user))


def can_send_code(user: User) -> bool:
    return is_smtp_enabled() and bool(user.email)


def is_verification_required(request: HttpRequest | Request, user: User) -> bool:
    """Whether a correct password must be followed by an emailed code."""
    if not in_rollout_group(ROLLOUT_RATE_OPTION, user.id) or is_demo_user(user):
        return False
    if user.has_2fa() or not is_smtp_enabled():
        return False

    remembered = request.get_signed_cookie(
        _known_browser_cookie(user), default=None, max_age=KNOWN_BROWSER_MAX_AGE
    )
    if remembered and constant_time_compare(remembered, _password_changed_at(user)):
        return False
    if not user.email:
        # There is nowhere to send a code, so asking would lock the account out for good.
        _record_result(request, user, "no_email")
        return False
    return True


def masked_email(user: User) -> str:
    local, at, domain = user.email.partition("@")
    return f"{local[:1]}***{at}{domain}"


def _hash_code(pending_id: str, user: User, code: str) -> str:
    # Covers the password hash, so a password change also cancels codes already sent.
    return salted_hmac(
        "sentry.auth.sign_in_verification",
        f"{pending_id}:{user.get_session_auth_hash()}:{code}",
        algorithm="sha256",
    ).hexdigest()


def start_verification(request: HttpRequest | Request, user: User, org_slug: str | None) -> None:
    """Email a new code and hold the sign-in in the session until the code comes back."""
    code = get_random_string(CODE_LENGTH, "0123456789")
    try:
        if _count(_codes_sent_key(user), timedelta(hours=1)) > MAX_CODES_PER_HOUR:
            raise TooManyCodesSent
        _send_code(user, code, request.META["REMOTE_ADDR"])
    except TooManyCodesSent:
        _record_result(request, user, "send_rate_limited")
        raise
    except Exception as error:
        _record_result(request, user, "send_failed", error)
        raise VerificationUnavailable from None

    # Only now, so that the previous code still works when a new one can't be sent.
    pending_id = secrets.token_hex(16)
    request.session[PENDING_SESSION_KEY] = PendingSignIn(
        id=pending_id,
        user_id=user.id,
        created_at=time(),
        code_hash=_hash_code(pending_id, user, code),
        org_slug=org_slug,
    )
    _record_result(request, user, "sent")


def get_pending_sign_in(request: Request) -> tuple[User, PendingSignIn] | None:
    pending: PendingSignIn | None = request.session.get(PENDING_SESSION_KEY)
    if pending is None:
        _record_result(request, None, "no_pending_sign_in")
        return None

    user = User.objects.get_or_none(id=pending["user_id"], is_suspended=False)
    if pending["created_at"] < time() - CODE_MAX_AGE.total_seconds():
        _record_result(request, user, "expired")
        return None

    return (user, pending) if user is not None else None


def check_code(request: Request, user: User, pending: PendingSignIn, code: str) -> bool:
    """Count an attempt and check the code. A correct code ends the pending sign-in."""
    key = f"sign-in-verification:attempts:{pending['id']}"
    try:
        if _count(key, CODE_MAX_AGE) > MAX_ATTEMPTS_PER_CODE:
            _record_result(request, user, "attempts_rate_limited")
            raise TooManyAttempts

        if not constant_time_compare(pending["code_hash"], _hash_code(pending["id"], user, code)):
            _record_result(request, user, "incorrect")
            return False

        # A copy of the session cookie can bring a finished sign-in back.
        is_first_use = _redis_client().set(
            f"sign-in-verification:used:{pending['id']}",
            "1",
            ex=int(CODE_MAX_AGE.total_seconds()),
            nx=True,
        )
    except (RedisError, RedisClusterException) as error:
        _record_result(request, user, "check_failed", error)
        raise VerificationUnavailable from None

    if not is_first_use:
        _record_result(request, user, "reused")
        return False

    del request.session[PENDING_SESSION_KEY]
    _record_result(request, user, "verified")
    return True


def _send_code(user: User, code: str, ip_address: str) -> None:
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
            "datetime": timezone.now(),
            "recover_url": absolute_uri(reverse("sentry-account-recover")),
        },
    )
    message.send_async([user.email], raise_on_failure=True)
