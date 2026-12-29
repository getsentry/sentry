from typing import TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotAuthenticated, NotFound, PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.helpers.auth import get_auth_success_payload
from sentry.api.serializers.models.auth import (
    AuthMfaRequiredSerializer,
    AuthSuccessSerializer,
    serialize_auth_mfa_required,
)
from sentry.apidocs.constants import (
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_TOO_MANY_REQUESTS,
    RESPONSE_UNAUTHORIZED,
)
from sentry.auth import access, sign_in_verification, sso_fallback
from sentry.auth.principal import acting_user_id
from sentry.organizations.services.organization import organization_service
from sentry.ratelimits.config import RateLimitConfig
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.users.models.authenticator import Authenticator
from sentry.users.models.user import User
from sentry.utils import auth


class AuthOrganizationSsoFallbackRequest(TypedDict):
    next: str | None


class AuthOrganizationSsoFallbackRequestSerializer(
    serializers.Serializer[None, AuthOrganizationSsoFallbackRequest]
):
    next = serializers.CharField(allow_null=True, default=None, required=False)


@extend_schema(tags=["Users"])
@control_silo_endpoint
class AuthOrganizationSsoFallbackEndpoint(Endpoint):
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    owner = ApiOwner.FOUNDATIONS
    # An organization permission would ask for SSO, which is what the owner can't complete.
    permission_classes = ()
    csrf_protect = True

    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.IP: RateLimit(limit=20, window=60),
                RateLimitCategory.USER: RateLimit(limit=10, window=60),
            },
        }
    )

    @extend_schema(
        operation_id="Continue to an organization without SSO",
        request=AuthOrganizationSsoFallbackRequestSerializer,
        responses={
            200: AuthSuccessSerializer,
            202: AuthMfaRequiredSerializer,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            429: RESPONSE_TOO_MANY_REQUESTS,
        },
    )
    def post(self, request: Request, organization_id_or_slug: str) -> Response:
        """
        Let a signed-in owner continue without SSO while no owner has linked it.

        Responds with 202 when the owner has to verify that it's them: with a second factor
        at `/auth/2fa/`, or with the emailed code at `/auth/login/verify/` when the response
        has `emailVerificationRequired`.
        """
        serializer = AuthOrganizationSsoFallbackRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Only a browser session can complete or skip SSO.
        user_id = acting_user_id(request.user)
        if request.auth is not None or user_id is None:
            raise NotAuthenticated

        organization_context = organization_service.get_access_context_by_slug(
            slug=organization_id_or_slug,
            only_visible=True,
            user_id=user_id,
            include_resource_ids=False,
        )
        if organization_context is None or organization_context.member is None:
            raise NotFound

        organization = organization_context.organization
        organization_access = access.from_request_org_and_scopes(
            request=request, rpc_user_org_context=organization_context
        )
        if not organization_access.can_skip_sso:
            raise PermissionDenied("This organization requires SSO. Sign in with SSO to continue.")

        user = User.objects.get(id=user_id)
        auth.initiate_login(
            request, serializer.validated_data["next"] or request.session.get("_next")
        )
        sso_fallback.start(request, user, organization)

        if user.has_2fa():
            # Asks for the second factor again, even if this session already passed it.
            auth.login(request, user, passed_2fa=False)
            interfaces = Authenticator.objects.all_interfaces_for_user(user)
            return Response(
                serialize_auth_mfa_required(
                    user, [interface.interface_id for interface in interfaces]
                ),
                status=202,
            )

        if not sign_in_verification.can_send_code(user):
            # There is no other way to verify, so asking would lock the owner out.
            sso_fallback.finish(request, user)
            return Response(get_auth_success_payload(request, user))

        try:
            sign_in_verification.start_verification(request, user, organization.slug)
        except sign_in_verification.TooManyCodesSent:
            return Response(
                {"detail": "Too many codes requested. Try again in an hour."}, status=429
            )
        except sign_in_verification.VerificationUnavailable:
            return Response(
                {"detail": "Couldn't send your code. Try again in a few minutes."}, status=503
            )
        return Response(
            {
                "emailVerificationRequired": True,
                "maskedEmail": sign_in_verification.masked_email(user),
            },
            status=202,
        )
