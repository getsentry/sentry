from __future__ import annotations

import logging

from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache

from sentry import ratelimits as ratelimiter
from sentry.auth.email_verification import (
    DEFAULT_MAX_AGE_MINUTES,
    build_signup_verification_url,
    hash_email,
)
from sentry.auth.signup_verification_code import check_signup_code
from sentry.utils.dates import format_duration
from sentry.web.frontend.base import BaseView, control_silo_view
from sentry.web.frontend.signup_email_verification import (
    PENDING_EXPIRY_TEXT_SESSION_KEY,
    PENDING_VERIFICATION_CODE_SESSION_KEY,
    PENDING_VERIFICATION_SESSION_KEY,
    _get_signup_url,
)

logger = logging.getLogger("getsentry.signup")

# The link minted for an accepted code is followed right away by the same browser.
CODE_LINK_MAX_AGE_MINUTES = 5


@control_silo_view
class SignupVerificationPendingView(BaseView):
    auth_required = False

    @method_decorator(never_cache)
    def handle(self, request: HttpRequest) -> HttpResponseBase:
        email = request.session.get(PENDING_VERIFICATION_SESSION_KEY)
        if not email:
            logger.warning("signup_verification.email_missing_from_session")
            return self.redirect(_get_signup_url())

        if request.method == "POST":
            return self._handle_code(request, email)
        return self._render_pending(request, email)

    def _render_pending(
        self, request: HttpRequest, email: str, code_error: str | None = None
    ) -> HttpResponseBase:
        max_age_minutes = request.session.get(
            PENDING_EXPIRY_TEXT_SESSION_KEY, DEFAULT_MAX_AGE_MINUTES
        )
        context = {
            "email": email,
            "expiry_text": format_duration(max_age_minutes, floor_to_largest_unit=False),
            "signup_url": _get_signup_url(),
            "accepts_code": PENDING_VERIFICATION_CODE_SESSION_KEY in request.session,
            "code_error": code_error,
        }
        status = 400 if code_error else 200
        return self.respond("sentry/signup-verification-pending.html", context, status=status)

    def _handle_code(self, request: HttpRequest, email: str) -> HttpResponseBase:
        pending_code = request.session.get(PENDING_VERIFICATION_CODE_SESSION_KEY)
        if not pending_code:
            # This signup's email only has a link.
            return self.redirect(request.path)

        ip_address = request.META["REMOTE_ADDR"]
        if ratelimiter.backend.is_limited(
            f"signup-verify-code:ip:{ip_address}", limit=10, window=60
        ):
            return self._render_pending(
                request, email, code_error="Too many attempts. Wait a moment and try again."
            )

        email_hash = hash_email(email)
        if not check_signup_code(
            pending_code["verification_id"], email, request.POST.get("code", "")
        ):
            logger.info("signup_verification.code_rejected", extra={"email_hash": email_hash})
            return self._render_pending(
                request, email, code_error="That code didn't work. Check the email and try again."
            )

        del request.session[PENDING_VERIFICATION_CODE_SESSION_KEY]
        logger.info(
            "signup_verification.code_accepted",
            extra={"email_hash": email_hash, "signup_method": pending_code["url_name"]},
        )
        # Finish through the link view, so code and link signups share one completion
        # path, including its same-session check.
        return self.redirect(
            build_signup_verification_url(
                email, pending_code["url_name"], CODE_LINK_MAX_AGE_MINUTES
            )
        )
