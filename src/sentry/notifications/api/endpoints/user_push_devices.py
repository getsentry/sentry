import re
from typing import TypedDict

from django.db import router, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.serializers import serialize
from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.api.utils import to_valid_int_id
from sentry.auth.principal import is_acting_user
from sentry.notifications.models.pushdevice import PushDevice, PushEnvironment, PushPlatform
from sentry.notifications.platform.push.apns import is_allowed_bundle_id
from sentry.notifications.serializers import PushDeviceSerializer
from sentry.users.api.bases.user import UserEndpoint, UserPermission
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser

# Apple doesn't fix the token's length, but it's always hex-encoded by the app.
_APNS_TOKEN_PATTERN = re.compile(r"[0-9a-f]+", re.IGNORECASE)

# Every notification is sent to each of the user's devices.
MAX_DEVICES_PER_USER = 20


class PushDevicePermission(UserPermission):
    """
    Lets users manage only their own devices, even superusers: whoever registers a device for an
    account receives that account's notifications on it.
    """

    # Notifications contain issue details, so a token must already be able to read those, which
    # event:write includes. Unlike an unset scope map, this lets in OAuth tokens such as the
    # mobile app's.
    scope_map = {
        "POST": ["event:write", "event:admin"],
        "DELETE": ["event:write", "event:admin"],
    }

    def has_object_permission(
        self, request: Request, view: APIView, user: User | RpcUser | None
    ) -> bool:
        return user is not None and is_acting_user(request.user, user.id)


class PushDeviceData(TypedDict):
    platform: str
    token: str
    bundle_id: str
    environment: str


class PushDeviceValidator(CamelSnakeSerializer[PushDeviceData]):
    platform = serializers.ChoiceField(choices=[platform.value for platform in PushPlatform])
    token = serializers.CharField(max_length=1024)
    bundle_id = serializers.CharField(max_length=256)
    environment = serializers.ChoiceField(
        choices=[environment.value for environment in PushEnvironment]
    )

    def validate_token(self, value: str) -> str:
        if not _APNS_TOKEN_PATTERN.fullmatch(value):
            raise serializers.ValidationError("Must be the hex-encoded APNs device token.")
        # One token must not register twice under different casing.
        return value.lower()

    def validate_bundle_id(self, value: str) -> str:
        if not is_allowed_bundle_id(value):
            raise serializers.ValidationError("This app can't receive push notifications.")
        return value


@control_silo_endpoint
class UserPushDevicesEndpoint(UserEndpoint):
    owner = ApiOwner.NOTIFICATIONS
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    permission_classes = (PushDevicePermission,)

    @extend_schema(request=PushDeviceValidator)
    def post(self, request: Request, user: User) -> Response:
        """
        Register a device for the user's push notifications. The app can call this on every launch:
        registering the same token again updates its device. A token registered by another user
        moves to this one, since the app on that device has switched accounts. A user who goes over
        the maximum number of devices loses the ones that registered longest ago.
        """
        validator = PushDeviceValidator(data=request.data)
        if not validator.is_valid():
            return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)
        data = validator.validated_data

        with transaction.atomic(router.db_for_write(PushDevice)):
            # Saving also moves date_updated forward, which protects the device from being deleted
            # because of an older report that the token was dead.
            device, created = PushDevice.objects.update_or_create(
                platform=data["platform"],
                token=data["token"],
                bundle_id=data["bundle_id"],
                environment=data["environment"],
                defaults={"user": user},
            )
            other_devices = PushDevice.objects.filter(user=user).exclude(id=device.id)
            excess_ids = other_devices.order_by("-date_updated", "-id").values_list(
                "id", flat=True
            )[MAX_DEVICES_PER_USER - 1 :]
            PushDevice.objects.filter(id__in=list(excess_ids)).delete()
        return Response(
            serialize(device, request.user, PushDeviceSerializer()),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


@control_silo_endpoint
class UserPushDeviceDetailsEndpoint(UserEndpoint):
    owner = ApiOwner.NOTIFICATIONS
    publish_status = {"DELETE": ApiPublishStatus.PRIVATE}
    permission_classes = (PushDevicePermission,)

    def delete(self, request: Request, user: User, device_id: str) -> Response:
        """
        Unregister one of the user's devices, such as when they log out of the app.
        """
        deleted, _ = PushDevice.objects.filter(
            id=to_valid_int_id("device_id", device_id, raise_404=True), user=user
        ).delete()
        if not deleted:
            raise ResourceDoesNotExist
        return Response(status=status.HTTP_204_NO_CONTENT)
