import logging
from collections.abc import Iterable

from django.conf import settings
from django.db import router, transaction
from django.db.models import QuerySet
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.fields import CharField
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import analytics, features, options, ratelimits
from sentry.analytics.events.api_token_created import ApiTokenCreated
from sentry.analytics.events.api_token_deleted import ApiTokenDeleted
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.decorators import require_sudo
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.helpers.token_organization_grants import (
    InvalidOrganizationSelection,
    OrganizationSelection,
    are_token_organizations_enabled,
    check_organization_selection,
    require_recent_sign_in,
    save_token_organizations,
)
from sentry.api.permissions import DisallowImpersonatedTokenCreation, SentryIsAuthenticated
from sentry.api.serializers import serialize
from sentry.auth.elevated_mode import has_elevated_mode
from sentry.auth.principal import acting_user_id, require_user
from sentry.hybridcloud.models.outbox import (
    OutboxDatabaseError,
    OutboxFlushError,
    outbox_context,
)
from sentry.models.apiorganizationgrant import ApiOrganizationGrant
from sentry.models.apitoken import ApiToken
from sentry.security.utils import capture_security_activity
from sentry.types.token import AuthTokenType
from sentry.users.models.user import User
from sentry.users.services.user.service import user_service

logger = logging.getLogger(__name__)

ALLOWED_FIELDS = ["name", "tokenId"]

CREATE_RATE_LIMIT_WINDOW = 24 * 60 * 60


def can_use_scope_bundles(user: User) -> bool:
    # Personal tokens aren't tied to an organization, so bundles are allowed once any
    # organization the user belongs to has them. Access still caps a bundle's scopes to the
    # user's role in whichever organization the token is used against.
    return any(
        features.has("organizations:permission-bundles", organization, actor=user)
        for organization in user_service.get_organizations(user_id=user.id)
    )


def is_creation_rate_limited(ip_address: str) -> bool:
    limit = options.get("api.rate-limit.personal-token-create")
    return bool(limit) and ratelimits.backend.is_limited(
        f"api-token-create:ip:{ip_address}", limit=limit, window=CREATE_RATE_LIMIT_WINDOW
    )


class TokenOrganizationIdsField(serializers.ListField):
    child = serializers.IntegerField()

    def to_internal_value(self, data: list[object]) -> list[int]:
        if not are_token_organizations_enabled():
            raise serializers.ValidationError("Choosing organizations isn't available yet.")
        return super().to_internal_value(data)


def check_token_organizations(
    request: Request,
    organization_ids: Iterable[int],
    current_grants: QuerySet[ApiOrganizationGrant],
) -> OrganizationSelection:
    try:
        return check_organization_selection(request, organization_ids, current_grants)
    except InvalidOrganizationSelection:
        raise serializers.ValidationError(
            {"organizationIds": ["You aren't a member of one of these organizations."]}
        )


class ApiTokenSerializer(serializers.Serializer):
    name = CharField(max_length=255, allow_blank=True, required=False)
    scopes = serializers.MultipleChoiceField(required=True, choices=list(settings.SENTRY_SCOPES))
    organizationIds = TokenOrganizationIdsField(required=False)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if are_token_organizations_enabled() and "organizationIds" not in attrs:
            raise serializers.ValidationError(
                {"organizationIds": ["Choose the organizations this token can access."]}
            )
        return attrs

    def validate_scopes(self, scopes: set[str]) -> set[str]:
        bundles = scopes & settings.SENTRY_SCOPE_BUNDLES.keys()
        if bundles and not can_use_scope_bundles(self.context["user"]):
            raise serializers.ValidationError(
                f"Scope bundles are not available: {', '.join(sorted(bundles))}"
            )
        return scopes


def get_appropriate_user_id(request: Request) -> int:
    """
    Gets the user id to use for the request, based on what the current state of the request is.
    If the request is made by a superuser, then they are allowed to act on behalf of other user's data.
    Therefore, when GET or DELETE endpoints are invoked by the superuser, we may utilize a provided user_id.

    The user_id to use comes from the GET or BODY parameter based on the request type.
    For GET endpoints, the GET dict is used.
    For all others, the DATA dict is used.
    """
    assert request.user.is_authenticated

    # Get the user id for the user that made the current request as a baseline default
    user_id = require_user(request).id
    if has_elevated_mode(request):
        datastore = request.GET if request.GET else request.data
        # If a userId override is not found, use the id for the user who made the request
        try:
            user_id = int(datastore.get("userId", user_id))
        except ValueError:
            raise ResourceDoesNotExist(detail="Invalid user ID")

    return user_id


@control_silo_endpoint
class ApiTokensEndpoint(Endpoint):
    owner = ApiOwner.SECURITY
    publish_status = {
        "DELETE": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PRIVATE,
        "POST": ApiPublishStatus.PRIVATE,
    }
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (SentryIsAuthenticated, DisallowImpersonatedTokenCreation)

    @method_decorator(never_cache)
    def get(self, request: Request) -> Response:
        user_id = get_appropriate_user_id(request=request)

        token_list = list(
            ApiToken.objects.filter(application__isnull=True, user_id=user_id).select_related(
                "application"
            )
        )
        return Response(serialize(token_list, request.user, include_token=False))

    @method_decorator(never_cache)
    def post(self, request: Request) -> Response:
        user = require_user(request)
        serializer = ApiTokenSerializer(data=request.data, context={"user": user})

        if serializer.is_valid():
            result = serializer.validated_data

            selection: OrganizationSelection | None = None
            if "organizationIds" in result:
                selection = check_token_organizations(
                    request, result["organizationIds"], ApiOrganizationGrant.objects.none()
                )
                require_recent_sign_in(request)
            else:
                require_sudo(request)

            ip_address = request.META["REMOTE_ADDR"]
            if is_creation_rate_limited(ip_address):
                capture_security_activity(
                    account=user,
                    type="api-token-rate-limited",
                    actor=user,
                    ip_address=ip_address,
                    send_email=False,
                )
                return Response(
                    {
                        "detail": "Too many personal tokens were created from your network today. Try again tomorrow, or use an existing token."
                    },
                    status=429,
                )

            token: ApiToken | None = None
            try:
                # This transaction is required to bind the token to a variable
                # when replication fails. The outbox_context is just to flag
                # that this is an outbox-producing operation.
                with outbox_context(transaction.atomic(router.db_for_write(ApiToken))):
                    token = ApiToken.objects.create(
                        user_id=user.id,
                        name=result.get("name", None),
                        token_type=AuthTokenType.USER,
                        scope_list=result["scopes"],
                        expires_at=None,
                    )
                    if selection is not None:
                        save_token_organizations(token, selection)
            except (OutboxDatabaseError, OutboxFlushError):
                if token is None:
                    raise

                # Guard against replication fanout failures. The key has been
                # minted, and its outbox has been committed alongside it,
                # guaranteeing that it will eventually be valid in all regions.
                logger.warning(
                    "api_tokens.outbox-flush-failure",
                    extra={"token_id": token.id, "user_id": user.id},
                    exc_info=True,
                )

            capture_security_activity(
                account=user,
                type="api-token-generated",
                actor=user,
                ip_address=ip_address,
                context={},
                send_email=True,
            )

            analytics.record(ApiTokenCreated(user_id=user.id))

            return Response(serialize(token, request.user), status=201)
        return Response(serializer.errors, status=400)

    @method_decorator(never_cache)
    def delete(self, request: Request) -> Response[dict[str, object] | None]:
        user_id = get_appropriate_user_id(request=request)

        token_id = request.data.get("tokenId", None)
        # Account for token_id being 0, which can be considered valid
        if token_id is None:
            return Response({"tokenId": token_id}, status=400)

        with outbox_context(transaction.atomic(router.db_for_write(ApiToken)), flush=False):
            token_to_delete: ApiToken | None = ApiToken.objects.get_or_none(
                id=token_id, application__isnull=True, user_id=user_id
            )

            if token_to_delete is None:
                return Response({"tokenId": token_id, "userId": user_id}, status=400)

            token_to_delete.delete()

        analytics.record(ApiTokenDeleted(user_id=acting_user_id(request.user)))

        return Response(status=204)
