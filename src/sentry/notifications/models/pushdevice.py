from __future__ import annotations

from enum import StrEnum

from django.conf import settings
from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    DefaultFieldsModel,
    FlexibleForeignKey,
    control_silo_model,
    sane_repr,
)


class PushPlatform(StrEnum):
    IOS = "ios"


class PushEnvironment(StrEnum):
    """
    The APNs environment that issued the token, which is the only one that accepts it. Debug builds
    of an iOS app get sandbox tokens; TestFlight and App Store builds get production tokens.
    """

    SANDBOX = "sandbox"
    PRODUCTION = "production"


@control_silo_model
class PushDevice(DefaultFieldsModel):
    """
    A mobile app installation that can receive a user's push notifications.

    Whoever holds the token and our push credentials can notify the device, so never log it or put
    it in task arguments. Refer to a device by its row ID instead.
    """

    __relocation_scope__ = RelocationScope.Excluded

    user = FlexibleForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    platform = models.CharField(
        max_length=32, choices=[(platform.value, platform.name) for platform in PushPlatform]
    )
    # Issued to the installation by the platform's push service. It can change over time.
    token = models.CharField(max_length=1024)
    bundle_id = models.CharField(max_length=256)
    environment = models.CharField(
        max_length=32,
        choices=[(environment.value, environment.name) for environment in PushEnvironment],
    )

    class Meta:
        app_label = "notifications"
        db_table = "notifications_pushdevice"
        constraints = [
            models.UniqueConstraint(
                fields=["token", "bundle_id", "platform", "environment"],
                name="notifications_pushdevice_unique_token",
            )
        ]

    # Leaves out the token.
    __repr__ = sane_repr("user_id", "platform", "bundle_id", "environment")
