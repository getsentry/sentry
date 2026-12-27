from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.integrations.types import ExternalProviderEnum
from sentry.notifications.defaults import (
    DEFAULT_ENABLED_PROVIDERS,
    NOTIFICATION_SETTINGS_TYPE_DEFAULTS,
)
from sentry.notifications.helpers import get_default_for_provider, get_providers_for_type
from sentry.notifications.types import NotificationSettingEnum, NotificationSettingsOptionEnum


@control_silo_endpoint
class NotificationDefaultsEndpoints(Endpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.NOTIFICATIONS
    permission_classes = ()

    def get(self, request: Request) -> Response:
        """
        Return the default config for notification settings.
        This becomes the fallback in the UI.
        """
        return Response(
            {
                "providerDefaults": [provider.value for provider in DEFAULT_ENABLED_PROVIDERS],
                # Replaces providerDefaults for these types.
                "providerDefaultsByType": {
                    NotificationSettingEnum.INBOX.value: [
                        provider
                        for provider in get_providers_for_type(NotificationSettingEnum.INBOX)
                        if get_default_for_provider(
                            NotificationSettingEnum.INBOX, ExternalProviderEnum(provider)
                        )
                        != NotificationSettingsOptionEnum.NEVER
                    ]
                },
                "typeDefaults": {
                    type.value: default.value
                    for type, default in NOTIFICATION_SETTINGS_TYPE_DEFAULTS.items()
                },
            }
        )
