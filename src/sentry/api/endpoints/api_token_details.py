import logging

from django.db import router, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.fields import CharField
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import analytics
from sentry.analytics.events.api_token_deleted import ApiTokenDeleted
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.endpoints.api_tokens import get_appropriate_user_id
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.helpers.token_organization_selection import (
    OrganizationSelection,
    TokenOrganizationIdsField,
    check_organization_selection,
    get_organization_names,
    lock_added_memberships,
    save_token_organizations,
)
from sentry.api.permissions import (
    DisallowAgentToken,
    DisallowImpersonatedTokenCreation,
    SentryIsAuthenticated,
)
from sentry.api.serializers import serialize
from sentry.api.utils import to_valid_int_id
from sentry.auth.principal import is_acting_user, require_user
from sentry.hybridcloud.models.outbox import (
    OutboxDatabaseError,
    OutboxFlushError,
    outbox_context,
)
from sentry.models.apitoken import ApiToken
from sentry.security.utils import capture_security_activity

ALLOWED_FIELDS = ["name", "tokenId", "organizationIds"]

logger = logging.getLogger(__name__)


class ApiTokenUpdateSerializer(serializers.Serializer):
    name = CharField(max_length=255, allow_blank=True, required=False)
    organizationIds = TokenOrganizationIdsField(required=False)

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        if not attrs:
            raise serializers.ValidationError({"name": ["This field is required."]})
        return attrs


@control_silo_endpoint
class ApiTokenDetailsEndpoint(Endpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
        "DELETE": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.SECURITY
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (
        SentryIsAuthenticated,
        DisallowAgentToken,
        DisallowImpersonatedTokenCreation,
    )

    def convert_args(
        self,
        request: Request,
        token_id: str,
        *args: object,
        **kwargs: object,
    ) -> tuple[tuple[object, ...], dict[str, object]]:
        validated_token_id = to_valid_int_id("token_id", token_id, raise_404=True)
        user_id = get_appropriate_user_id(request=request)
        try:
            kwargs["instance"] = ApiToken.objects.get(
                id=validated_token_id, application__isnull=True, user_id=user_id
            )
        except ApiToken.DoesNotExist:
            raise ResourceDoesNotExist(detail="Invalid token ID")

        return (args, kwargs)

    @method_decorator(never_cache)
    def get(self, request: Request, instance: ApiToken) -> Response:
        return Response(serialize(instance, request.user, include_token=False))

    @extend_schema(request=ApiTokenUpdateSerializer)
    @method_decorator(never_cache)
    def put(self, request: Request, instance: ApiToken) -> Response:
        keys = list(request.data.keys())
        if any(key not in ALLOWED_FIELDS for key in keys):
            return Response(
                {"error": "Only the name and organizations can be edited after creation"},
                status=403,
            )

        serializer = ApiTokenUpdateSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        result = serializer.validated_data

        selection: OrganizationSelection | None = None
        if "organizationIds" in result:
            if not is_acting_user(request.user, instance.user_id):
                raise PermissionDenied("Only the token's owner can choose its organizations.")
            selection = check_organization_selection(
                request,
                result["organizationIds"],
                instance.organization_ids or (),
            )

        try:
            with outbox_context(transaction.atomic(router.db_for_write(ApiToken))):
                if selection is not None:
                    lock_added_memberships(instance.user_id, selection)
                # Two edits at once must not mix their organizations.
                instance = ApiToken.objects.select_for_update().get(id=instance.id)
                if "name" in result:
                    instance.update(name=result["name"])
                if selection is not None:
                    save_token_organizations(instance, selection)
        except ApiToken.DoesNotExist:
            raise ResourceDoesNotExist(detail="Invalid token ID")
        except (OutboxDatabaseError, OutboxFlushError):
            # The change is saved, and its outbox reaches the cells on a later run.
            logger.warning(
                "api_tokens.outbox-flush-failure", extra={"token_id": instance.id}, exc_info=True
            )

        if selection is not None and selection.added:
            user = require_user(request)
            capture_security_activity(
                account=user,
                type="token-organizations-added",
                actor=user,
                ip_address=request.META["REMOTE_ADDR"],
                context={
                    "token_label": (
                        f"Your personal token {instance.name}"
                        if instance.name
                        else f"Your personal token ending in {instance.token_last_characters}"
                    ),
                    "organizations": get_organization_names(user.id, selection.added),
                },
            )

        return Response(serialize(instance, request.user, include_token=False), status=200)

    @method_decorator(never_cache)
    def delete(self, request: Request, instance: ApiToken) -> Response:
        user_id = get_appropriate_user_id(request=request)

        instance.delete()
        analytics.record(
            ApiTokenDeleted(
                user_id=user_id,
            )
        )
        return Response(status=204)
