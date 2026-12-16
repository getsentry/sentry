from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user as auth_get_user
from django.contrib.auth.models import AnonymousUser
from django.http.request import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.deprecation import MiddlewareMixin
from django.utils.functional import SimpleLazyObject
from django.utils.module_loading import import_string
from rest_framework.authentication import get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from sentry import options
from sentry.api.authentication import (
    AgentTokenAuthentication,
    ApiKeyAuthentication,
    OrgAuthTokenAuthentication,
    ServiceAccountTokenAuthentication,
    UserAuthTokenAuthentication,
    ViewerContextAuthentication,
)
from sentry.auth.principal import set_request_principal
from sentry.silo.base import SiloMode
from sentry.users.models.user import User
from sentry.users.models.userip import UserIP
from sentry.users.services.user.service import user_service
from sentry.utils import metrics, redis
from sentry.utils.auth import AuthUserPasswordExpired, logger

# Same order as the API, so rate limits key on the identity the endpoint gets.
TOKEN_AUTHENTICATION = (
    *map(import_string, settings.SENTRY_EXTRA_API_AUTHENTICATION),
    UserAuthTokenAuthentication,
    OrgAuthTokenAuthentication,
    ServiceAccountTokenAuthentication,
    AgentTokenAuthentication,
    ApiKeyAuthentication,
)

# At most one nonce lookup per user and cell in this window, however fast a client retries.
NONCE_CHECK_WINDOW_SECONDS = 10


def _claim_nonce_check(user_id: int) -> bool:
    client = redis.redis_clusters.get(settings.SENTRY_RATE_LIMIT_REDIS_CLUSTER)
    key = f"auth.invalid-nonce.checked.{user_id}"
    claimed = client.set(key, "1", ex=NONCE_CHECK_WINDOW_SECONDS, nx=True)
    return bool(claimed)


def _invalid_nonce_reason(user_id: int, session_nonce: str) -> str:
    if not session_nonce:
        return "no_nonce"
    # Control reads users from its own database, so the nonce it just compared is current.
    if SiloMode.get_current_mode() == SiloMode.CONTROL:
        return "old_session"
    if not options.get("auth.invalid-nonce.check-control.enabled"):
        return "unchecked"
    try:
        claimed = _claim_nonce_check(user_id)
    except Exception:
        logger.exception("user.auth.invalid-nonce.throttle-failed")
        return "check_failed"
    if not claimed:
        return "throttled"
    try:
        current_users = user_service.get_many(filter={"user_ids": [user_id]})
    except Exception:
        logger.exception("user.auth.invalid-nonce.check-failed")
        return "check_failed"
    current_nonces = [current_user.session_nonce for current_user in current_users]
    # The cookie holds control's current nonce, so only this cell's cached copy of the user is behind.
    if session_nonce in current_nonces:
        return "stale_cache"
    return "old_session"


def get_user(request: HttpRequest) -> User | AnonymousUser:
    if not hasattr(request, "_cached_user"):
        user = auth_get_user(request)
        # If the user bound to this request matches a real user,
        # we need to validate the session's nonce. This nonce is
        # to make sure that the session is valid for effectively the
        # current "version" of the user. When security related
        # actions take place, this nonce will rotate causing a
        # mismatch here forcing the session to be logged out and
        # requiring re-validation.
        if user.is_authenticated and not user.is_sentry_app:
            # We only need to check the nonce if there is a nonce
            # currently set on the User. By default, the value will
            # be None until the first action has been taken, at
            # which point, a nonce will always be required.
            session_nonce = request.session.get("_nonce", "")
            if user.session_nonce and session_nonce != user.session_nonce:
                # If the nonces don't match, this session is anonymous.
                reason = _invalid_nonce_reason(user.id, session_nonce)
                metrics.incr("auth.invalid_nonce", tags={"reason": reason}, sample_rate=1.0)
                logger.info(
                    "user.auth.invalid-nonce",
                    extra={
                        "ip_address": request.META["REMOTE_ADDR"],
                        "user_id": user.id,
                        "reason": reason,
                    },
                )
                user = AnonymousUser()
            else:
                UserIP.log(user, request.META["REMOTE_ADDR"])
        setattr(request, "_cached_user", user)
    cached_user: User | AnonymousUser = getattr(request, "_cached_user")
    return cached_user


class AuthenticationMiddleware(MiddlewareMixin):
    def process_request(self, request: Request) -> None:
        if request.path.startswith("/api/0/internal/rpc/"):
            # Avoid doing RPC authentication when we're already
            # in an RPC request.
            set_request_principal(request, AnonymousUser(), None)
            return

        if request.path.startswith("/api/0/secret-scanning/revoke/"):
            # Anyone can report a leaked token here, so the endpoint is
            # unauthenticated by design. Authenticating a submitted credential
            # would make the response a token-validity oracle: a valid token would
            # pick the user rate-limit bucket (with different response headers than
            # the anonymous IP bucket) and have its last-used record touched, both
            # observable without the token's owner. Treat the request as anonymous
            # so it is always rate-limited by IP.
            set_request_principal(request, AnonymousUser(), None)
            return

        auth = get_authorization_header(request).split()

        if auth:
            for authenticator_class in TOKEN_AUTHENTICATION:
                authenticator = authenticator_class()
                if not authenticator.accepts_auth(auth):
                    continue
                try:
                    result = authenticator.authenticate(request)
                except AuthenticationFailed:
                    result = None
                if result:
                    set_request_principal(request, *result)
                else:
                    # default to anonymous user and use IP ratelimit
                    set_request_principal(
                        request, SimpleLazyObject(lambda: get_user(request)), None
                    )
                return

        # Try viewer context authentication (signed headers from trusted services)
        try:
            result = ViewerContextAuthentication().authenticate(request)
        except AuthenticationFailed:
            result = None
        if result:
            set_request_principal(request, *result)
            return

        # default to anonymous user and use IP ratelimit
        set_request_principal(request, SimpleLazyObject(lambda: get_user(request)), None)

    def process_exception(
        self, request: HttpRequest, exception: Exception
    ) -> HttpResponseBase | None:
        if isinstance(exception, AuthUserPasswordExpired):
            from sentry.users.web.accounts import expired

            return expired(request, exception.user)
        else:
            return None
