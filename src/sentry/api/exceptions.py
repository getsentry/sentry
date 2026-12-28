from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, ClassVar, cast

from django.contrib.auth import REDIRECT_FIELD_NAME
from django.contrib.auth.models import AnonymousUser
from django.http.request import HttpRequest
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied

from sentry.models.organization import Organization
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser

if TYPE_CHECKING:
    from rest_framework.exceptions import _Detail
from sentry.utils.auth import construct_link_with_query
from sentry.utils.http import absolute_uri, is_using_customer_domain


class ResourceDoesNotExist(APIException):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "The requested resource does not exist"


class InsufficientScope(PermissionDenied):
    """A token-authorized request denied for lacking the required scope.

    Renders as an ordinary ``403`` (DRF's default ``PermissionDenied`` body is unchanged),
    but advertises the required scopes via the RFC 6750 ``insufficient_scope`` challenge.
    ``custom_exception_handler`` copies ``auth_header`` onto the ``WWW-Authenticate`` header.
    """

    def __init__(self, required_scopes: Iterable[str]) -> None:
        super().__init__()
        scope = " ".join(sorted(required_scopes))
        self.auth_header = f'Bearer error="insufficient_scope", scope="{scope}"'


# Set on the request by the scope check when a token is denied for insufficient scope, and
# read by Endpoint.permission_denied to raise InsufficientScope. Lets has_permission stay a
# plain bool while the view still emits the RFC 6750 challenge.
INSUFFICIENT_SCOPE_ATTR = "_insufficient_scope_required"


class SentryAPIException(APIException):
    code = ""
    message = ""
    # The keys this exception's `extra` can carry. The API schema publishes them
    # (sentry.apidocs.error_codes), and a test checks them against `__init__`.
    extra_keys: ClassVar[tuple[str, ...]] = ()
    # Whether the user can clear this error by acting in Sentry, such as logging in
    # with SSO or confirming their password. Each 401 and 403 subclass sets it, and
    # the API schema publishes it as `x-sentry-auth-challenge`.
    auth_challenge: ClassVar[bool] = False

    def __init__(
        self,
        code: str | None = None,
        message: str | None = None,
        detail: object = None,
        **kwargs: object,
    ) -> None:
        # Note that we no longer call the base `__init__` here. This is because
        # DRF now forces all detail messages that subclass `APIException` to a
        # string, which breaks our format.
        # https://www.django-rest-framework.org/community/3.0-announcement/#miscellaneous-notes
        if detail is None:
            detail = {
                "code": code or self.code,
                "message": message or self.message,
                "extra": kwargs,
            }

        self.detail = cast("dict[str, _Detail]", {"detail": detail})


class BadRequest(SentryAPIException):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "invalid-request"
    message = "Invalid request"


class ParameterValidationError(SentryAPIException):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "parameter-validation-error"
    extra_keys = ("context",)

    def __init__(self, message: str, context: list[str] | None = None) -> None:
        super().__init__(message=message, context=".".join(context or []))


def get_sso_login_url(
    organization: Organization | RpcOrganization, request: HttpRequest, link_identity: bool = False
) -> str:
    """
    Pass `link_identity` for a user who can already access the organization without SSO.
    Otherwise the login page sends them back without offering SSO.
    """
    login_url = reverse("sentry-auth-organization", args=[organization.slug])
    if is_using_customer_domain(request):
        login_url = organization.absolute_url(path=login_url)
    if link_identity:
        login_url = construct_link_with_query(path=login_url, query_params={"link": "1"})
    return login_url


class SsoRequired(SentryAPIException):
    status_code: int = status.HTTP_401_UNAUTHORIZED
    code = "sso-required"
    auth_challenge = True
    message = "Must login via SSO"
    extra_keys: ClassVar[tuple[str, ...]] = ("loginUrl", "organizationSlug")

    def __init__(
        self,
        organization: Organization | RpcOrganization,
        request: HttpRequest,
        after_login_redirect: str | None = None,
        link_identity: bool = False,
    ) -> None:
        login_url = get_sso_login_url(organization, request, link_identity)
        if after_login_redirect:
            query_params = {REDIRECT_FIELD_NAME: after_login_redirect}
            login_url = construct_link_with_query(path=login_url, query_params=query_params)

        super().__init__(loginUrl=login_url, organizationSlug=organization.slug)


class TokenReplacementRequired(SsoRequired):
    """
    The organization requires SSO, and this token was created without it.

    A 403, because the token still works for other organizations. `detail` is a plain string,
    since that is the only form sentry-cli prints as a message. Clients that need to recognize
    the error can read the ``WWW-Authenticate`` header.

    Subclasses SsoRequired so callers that skip organizations needing SSO skip these too.
    """

    status_code = status.HTTP_403_FORBIDDEN
    code = ""
    auth_challenge = False
    auth_header = 'Bearer error="token_replacement_required"'
    extra_keys = ()

    def __init__(self, organization: Organization | RpcOrganization) -> None:
        tokens_url = absolute_uri("/settings/account/api/auth-tokens/")
        SentryAPIException.__init__(
            self,
            detail=(
                f"The organization '{organization.slug}' requires single sign-on (SSO), and this "
                f"token was created without it. Sign in with SSO and create a new token at "
                f"{tokens_url}"
            ),
        )


class TokenAuthorizationRequired(SsoRequired):
    """
    The organization requires SSO, and this token isn't authorized for it. The response has
    the same form as TokenReplacementRequired, for the same reasons.
    """

    status_code = status.HTTP_403_FORBIDDEN
    code = ""
    auth_challenge = False
    auth_header = 'Bearer error="token_authorization_required"'
    extra_keys = ()

    def __init__(
        self, organization: Organization | RpcOrganization, *, is_application: bool
    ) -> None:
        if is_application:
            fix = "Sign in with SSO and reconnect the application"
        else:
            tokens_url = absolute_uri("/settings/account/api/auth-tokens/")
            fix = f"Sign in with SSO and authorize the token at {tokens_url}"
        SentryAPIException.__init__(
            self,
            detail=(
                f"The organization '{organization.slug}' requires single sign-on (SSO), and this "
                f"token isn't authorized for it. {fix}"
            ),
        )


class MemberDisabledOverLimit(SentryAPIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "member-disabled-over-limit"
    auth_challenge = True
    message = "Organization over member limit"
    extra_keys = ("next",)

    def __init__(self, organization: Organization | RpcOrganization) -> None:
        super().__init__(
            next=reverse("sentry-organization-disabled-member", args=[organization.slug])
        )


class SuperuserRequired(SentryAPIException):
    status_code = status.HTTP_403_FORBIDDEN
    code = "superuser-required"
    auth_challenge = True
    message = "You need to re-authenticate for superuser."
    # Only organization-scoped superuser checks pass it.
    extra_keys = ("orgSlug",)


class UserRequired(SentryAPIException):
    """The caller has no user behind it, e.g. a service account, but this needs one."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "user-required"
    auth_challenge = False
    message = "This action requires a user."


class StaffRequired(SentryAPIException):
    status_code = status.HTTP_403_FORBIDDEN
    code = "staff-required"
    auth_challenge = True
    message = "You need to re-authenticate for staff."


class DataSecrecyError(SentryAPIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "data-secrecy"
    auth_challenge = False


class SudoRequired(SentryAPIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "sudo-required"
    auth_challenge = True
    message = "Account verification required."
    extra_keys = ("username",)

    def __init__(self, user: User | RpcUser | AnonymousUser) -> None:
        super().__init__(username=user.username)


class PrimaryEmailVerificationRequired(SentryAPIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "primary-email-verification-required"
    auth_challenge = True
    message = "Primary email verification required."
    extra_keys = ("username",)

    def __init__(self, user: User | RpcUser | AnonymousUser) -> None:
        super().__init__(username=user.username)


class TwoFactorRequired(SentryAPIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "2fa-required"
    auth_challenge = True
    message = "Organization requires two-factor authentication to be enabled"


class ConflictError(APIException):
    status_code = status.HTTP_409_CONFLICT


class InvalidRepository(Exception):
    pass


class RequestTimeout(SentryAPIException):
    status_code = status.HTTP_408_REQUEST_TIMEOUT
    code = "request-timeout"
    message = "Proxied request timed out"
