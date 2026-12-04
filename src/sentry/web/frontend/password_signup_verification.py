from django.db import IntegrityError
from django.http import HttpRequest
from django.http.response import HttpResponseBase

from sentry.auth.registration import (
    PENDING_USER_ID_SESSION_KEY,
    clear_pending_password_signup_session,
    complete_pending_password_signup,
    get_pending_password_signup,
)
from sentry.users.models.pending_user import PendingUser
from sentry.users.models.user import User
from sentry.utils import auth
from sentry.web.frontend.base import control_silo_view
from sentry.web.frontend.signup_email_verification import BaseSignupVerificationView


@control_silo_view
class PasswordSignupVerificationView(BaseSignupVerificationView):
    """Complete password signup after verifying the link and browser session.

    Create the account, mark the email verified, and consume the pending signup
    in one transaction. After that transaction commits, sign the user in and
    clear the verification session state. Any provisioning that follows can fail
    independently of the verified account.
    """

    def handle_verified_email(self, request: HttpRequest, email: str) -> HttpResponseBase:
        pending_user_id = request.session.get(PENDING_USER_ID_SESSION_KEY)
        if not pending_user_id:
            return self._render_error(
                title="Signup error",
                message="Could not find your signup data. Please restart the signup process.",
            )

        pending = get_pending_password_signup(pending_user_id=pending_user_id, verified_email=email)
        if pending is None:
            return self._render_error(
                title="Signup error",
                message="Could not find your signup data. It may have expired. Please restart the signup process.",
            )

        return self.complete_signup(request, pending)

    def complete_signup(self, request: HttpRequest, pending: PendingUser) -> HttpResponseBase:
        """Complete a verified signup and return the browser response."""
        user = self.create_verified_account(request, pending)
        if isinstance(user, HttpResponseBase):
            return user

        return self.redirect(auth.get_login_redirect(request))

    def create_verified_account(
        self, request: HttpRequest, pending: PendingUser
    ) -> User | HttpResponseBase:
        try:
            user = complete_pending_password_signup(
                email=pending.email, name=pending.name, password_hash=pending.password
            )
        except IntegrityError:
            self._record_failure_metric("integrity_error")
            return self._render_error(
                title="Email already registered",
                message="An account with this email already exists. Please log in instead.",
            )

        signed_in = auth.login(request, user)
        clear_pending_password_signup_session(request)
        if not signed_in:
            return self.redirect(auth.get_login_redirect(request))

        return user
