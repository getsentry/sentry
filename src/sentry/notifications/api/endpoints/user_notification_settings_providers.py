from django.db import router, transaction
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.api.exceptions import ParameterValidationError
from sentry.api.serializers import serialize
from sentry.integrations.types import ExternalProviderEnum
from sentry.notifications.api.parsers.notifications import validate_type
from sentry.notifications.helpers import copy_workflow_settings_to_inbox, get_providers_for_type
from sentry.notifications.models.notificationsettingprovider import NotificationSettingProvider
from sentry.notifications.serializers import NotificationSettingsProviderSerializer
from sentry.notifications.types import NotificationSettingEnum, NotificationSettingsOptionEnum
from sentry.notifications.validators import UserNotificationSettingsProvidersDetailsSerializer
from sentry.users.api.bases.user import UserEndpoint
from sentry.users.models.user import User


@control_silo_endpoint
class UserNotificationSettingsProvidersEndpoint(UserEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.NOTIFICATIONS

    def get(self, request: Request, user: User) -> Response:
        """
        Retrieve the notification provider preferences for a user.
        Returns a list of NotificationSettingProvider rows.
        """
        notifications_settings = NotificationSettingProvider.objects.filter(
            user_id=user.id,
        )
        notification_type = request.GET.get("type")
        if notification_type:
            try:
                validate_type(notification_type)
            except ParameterValidationError:
                return self.respond({"type": ["Invalid type"]}, status=400)
            notifications_settings = notifications_settings.filter(
                type=notification_type,
            )

        notification_preferences = serialize(
            list(notifications_settings), request.user, NotificationSettingsProviderSerializer()
        )

        return Response(notification_preferences)

    def put(self, request: Request, user: User) -> Response:
        """
        Update the notification provider preferences for a user.
        Provider is an array of provider names. Providers left out are turned off, except push:
        a client that doesn't know about push leaves it out too, so push only turns off when
        it's in the optional disabledProviders array.
        Returns an array of NotificationSettingProvider rows for the updated providers.
        """
        serializer = UserNotificationSettingsProvidersDetailsSerializer(data=request.data)
        if not serializer.is_valid():
            return self.respond(serializer.errors, status=400)

        data = serializer.validated_data
        new_rows = []
        with transaction.atomic(router.db_for_write(NotificationSettingProvider)):
            for provider in get_providers_for_type(NotificationSettingEnum(data["type"])):
                if (
                    provider == ExternalProviderEnum.PUSH.value
                    and provider not in data["providers"]
                    and provider not in data.get("disabled_providers", [])
                ):
                    continue
                value = (
                    NotificationSettingsOptionEnum.ALWAYS.value
                    if provider in data["providers"]
                    else NotificationSettingsOptionEnum.NEVER.value
                )
                (
                    notification_setting_provider,
                    _,
                ) = NotificationSettingProvider.objects.update_or_create(
                    user_id=user.id,
                    scope_type=data["scope_type"],
                    scope_identifier=data["scope_identifier"],
                    type=data["type"],
                    provider=provider,
                    defaults={"value": value},
                )
                new_rows.append(notification_setting_provider)
            copy_workflow_settings_to_inbox(user, type=data["type"], scope_type=data["scope_type"])
        return Response(
            serialize(new_rows, request.user, NotificationSettingsProviderSerializer()),
            status=status.HTTP_201_CREATED,
        )
