from __future__ import annotations

import logging

from django.conf import settings
from django.core.signing import BadSignature
from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache

from sentry import analytics
from sentry import ratelimits as ratelimiter
from sentry.analytics.events.signup_email_verification import (
    SignupEmailVerificationClickedEvent,
)
from sentry.auth.email_verification import SignupLinkExpired, hash_email, verify_signup_link
from sentry.utils import metrics
from sentry.web.frontend.base import BaseView

PENDING_VERIFICATION_SESSION_KEY = "pending_signup_verification_email"
# Feeds the pending page's expiry_text display
PENDING_EXPIRY_TEXT_SESSION_KEY = "pending_signup_verification_expiry_minutes"
# {"verification_id": ..., "url_name": ...} for a signup whose email also carries a code
PENDING_VERIFICATION_CODE_SESSION_KEY = "pending_signup_verification_code"

logger = logging.getLogger("sentry.auth.signup_email_verification")


def _get_signup_url() -> str:
    return settings.SENTRY_SIGNUP_URL or "/auth/login/"


class BaseSignupVerificationView(BaseView):
    """
    Base class for signup email verification endpoints.

    Handles rate limiting, signed blob validation, and same-browser session
    enforcement. Subclasses implement handle_verified_email() for
    method-specific completion logic.
    """

    auth_required: bool = False
    record_analytics: bool = False

    @property
    def signup_method(self) -> str:
        resolver_match = self.request.resolver_match
        assert resolver_match is not None and resolver_match.url_name is not None
        return resolver_match.url_name

    def _record_clicked(self, request: HttpRequest, outcome: str, email: str | None = None) -> None:
        if email is None:
            email = request.session.get(PENDING_VERIFICATION_SESSION_KEY, "")
        email_hash = hash_email(email) if email else ""
        logger.info(
            "signup_verification.clicked",
            extra={
                "email_hash": email_hash,
                "outcome": outcome,
                "signup_method": self.signup_method,
            },
        )
        if self.record_analytics:
            analytics.record(
                SignupEmailVerificationClickedEvent(
                    email_hash=email_hash,
                    outcome=outcome,
                    signup_method=self.signup_method,
                )
            )

    def _record_failure_metric(self, reason: str) -> None:
        metrics.incr(
            "signup_verification.failure",
            tags={"reason": reason, "signup_method": self.signup_method},
            sample_rate=1.0,
            skip_internal=False,
        )

    def _render_error(self, title: str, message: str) -> HttpResponseBase:
        context = {
            "title": title,
            "message": message,
            "signup_url": _get_signup_url(),
        }
        return self.respond("sentry/signup-verification-error.html", context=context, status=400)

    @method_decorator(never_cache)
    def handle(self, request: HttpRequest, signed_data: str) -> HttpResponseBase:
        # use the same rate limit strategy as signup endpoint
        ip_address = request.META["REMOTE_ADDR"]
        if ratelimiter.backend.is_limited(f"signup-verify:ip:{ip_address}", limit=5, window=60):
            return self._render_error(
                title="Too many attempts",
                message="Please wait a moment and try again.",
            )
        if ratelimiter.backend.is_limited(
            f"signup-verify:ip:daily:{ip_address}", limit=50, window=86400
        ):
            return self._render_error(
                title="Too many attempts",
                message="Please wait a moment and try again.",
            )

        try:
            payload = verify_signup_link(signed_data)
        except SignupLinkExpired as e:
            self._record_clicked(request, "expired", email=e.email)
            return self._render_error(
                title="Link expired",
                message="This verification link has expired. Please restart the signup process.",
            )
        except (BadSignature, ValueError):
            self._record_clicked(request, "tampered")
            return self._render_error(
                title="Verification error",
                message="Something went wrong. Please restart the signup process.",
            )

        # enforce same session
        email = payload["email"].lower()
        email_in_session = request.session.get(PENDING_VERIFICATION_SESSION_KEY)
        if not email_in_session or email_in_session.lower() != email:
            self._record_clicked(request, "session_mismatch", email=email)
            return self._render_error(
                title="Verification error",
                message="Please open this link in the same browser where you started signing up, or restart the signup process.",
            )

        logger.info(
            "signup_verification.verified",
            extra={"email_hash": hash_email(email), "signup_method": self.signup_method},
        )
        self._record_clicked(request, "success", email=email)

        return self.handle_verified_email(request, email)

    def handle_verified_email(self, request: HttpRequest, email: str) -> HttpResponseBase:
        """
        Called after the email has been successfully verified.
        Subclasses implement method-specific completion logic.
        """
        raise NotImplementedError
