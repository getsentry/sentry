import logging
from typing import TypedDict

from django.db import router, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import ratelimits as ratelimiter
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.permissions import SentryIsAuthenticated
from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_TOO_MANY_REQUESTS
from sentry.auth.principal import require_user
from sentry.signals import email_verified
from sentry.users.models.user import User
from sentry.users.models.useremail import UserEmail

logger = logging.getLogger("sentry.accounts")

INVALID_TOKEN_DETAIL = "Invalid or expired email confirmation link"


class AuthConfirmEmailRequest(TypedDict):
    user_id: int
    token: str


class AuthConfirmEmailRequestSerializer(CamelSnakeSerializer[AuthConfirmEmailRequest]):
    user_id = serializers.IntegerField(min_value=1)
    token = serializers.CharField(max_length=64)


class AuthConfirmEmailTokenResponse(TypedDict):
    valid: bool
    email: str | None


class AuthConfirmEmailTokenResponseSerializer(serializers.Serializer):
    valid = serializers.BooleanField()
    email = serializers.EmailField(allow_null=True)


def is_rate_limited(user: User, action: str) -> bool:
    return ratelimiter.backend.is_limited(
        f"auth:confirm-email:{action}:{user.id}",
        limit=10,
        window=60,
    )


@extend_schema(tags=["Users"])
@control_silo_endpoint
class AuthConfirmEmailEndpoint(Endpoint):
    """
    Looks up and consumes the token from an email confirmation link. The link
    is only valid for the account it was sent to, so the signed-in user must
    match the user in the link.
    """

    publish_status = {"GET": ApiPublishStatus.PRIVATE, "POST": ApiPublishStatus.PRIVATE}
    owner = ApiOwner.FOUNDATIONS
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (SentryIsAuthenticated,)
    csrf_protect = True

    def _get_user_email(
        self, user: User, data: AuthConfirmEmailRequest, for_update: bool = False
    ) -> UserEmail | None:
        if user.id != data["user_id"]:
            return None
        queryset = UserEmail.objects.filter(user_id=user.id, validation_hash=data["token"])
        if for_update:
            queryset = queryset.select_for_update()
        return queryset.get_or_none()

    @extend_schema(
        operation_id="Look up an email confirmation token",
        parameters=[AuthConfirmEmailRequestSerializer],
        responses={200: AuthConfirmEmailTokenResponseSerializer, 429: RESPONSE_TOO_MANY_REQUESTS},
    )
    def get(self, request: Request) -> Response:
        user = require_user(request)
        if is_rate_limited(user, "lookup"):
            return Response({"detail": "Too many email confirmation attempts"}, status=429)

        serializer = AuthConfirmEmailRequestSerializer(data=request.query_params.dict())
        serializer.is_valid(raise_exception=True)

        user_email = self._get_user_email(user, serializer.validated_data)
        response: AuthConfirmEmailTokenResponse = {"valid": False, "email": None}
        if user_email is not None and user_email.hash_is_valid():
            response = {"valid": True, "email": user_email.email}
        return Response(response)

    @extend_schema(
        operation_id="Confirm an email address",
        request=AuthConfirmEmailRequestSerializer,
        responses={204: None, 400: RESPONSE_BAD_REQUEST, 429: RESPONSE_TOO_MANY_REQUESTS},
    )
    def post(self, request: Request) -> Response:
        user = require_user(request)
        if is_rate_limited(user, "confirm"):
            return Response({"detail": "Too many email confirmation attempts"}, status=429)

        serializer = AuthConfirmEmailRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic(router.db_for_write(UserEmail)):
            # Lock the row so two requests with the same link can't both
            # confirm it and send the verified signal twice.
            user_email = self._get_user_email(user, serializer.validated_data, for_update=True)
            if user_email is None or not user_email.hash_is_valid():
                return Response({"detail": INVALID_TOKEN_DETAIL}, status=400)

            user_email.is_verified = True
            user_email.validation_hash = ""
            user_email.save(update_fields=["is_verified", "validation_hash"])

        email_verified.send(email=user_email.email, sender=user_email)
        logger.info(
            "user.email.confirm",
            extra={
                "user_id": user.id,
                "ip_address": request.META["REMOTE_ADDR"],
                "useremail_id": user_email.id,
                "email": user_email.email.lower(),
            },
        )
        return Response(status=204)
