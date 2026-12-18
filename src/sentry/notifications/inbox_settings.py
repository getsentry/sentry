from __future__ import annotations

from sentry import features
from sentry.integrations.types import PERSONAL_NOTIFICATION_PROVIDERS
from sentry.notifications.models.notificationsettingoption import NotificationSettingOption
from sentry.notifications.models.notificationsettingprovider import NotificationSettingProvider
from sentry.notifications.types import (
    NotificationScopeEnum,
    NotificationSettingEnum,
    NotificationSettingsOptionEnum,
)
from sentry.users.models.user import User
from sentry.users.services.user.service import user_service


def _can_see_inbox_settings(user: User) -> bool:
    # Inbox settings are per user but the flag is per organization, so a user sees them as soon
    # as any of their organizations has Inbox.
    return any(
        features.has("organizations:universal-inbox", organization, actor=user)
        for organization in user_service.get_organizations(user_id=user.id)
    )


def copy_workflow_settings_to_inbox(user: User, *, type: str, scope_type: str) -> None:
    """
    After a save of user-level issue workflow settings, copies them to the user's Inbox settings,
    as 0022 and 0023 did, if the user can't see Inbox settings yet. Once a user can see their
    Inbox settings, issue workflow saves stop changing them.
    """
    if (
        type != NotificationSettingEnum.WORKFLOW.value
        or scope_type != NotificationScopeEnum.USER.value
        or _can_see_inbox_settings(user)
    ):
        return

    user_scope = {
        "user_id": user.id,
        "scope_type": NotificationScopeEnum.USER.value,
        "scope_identifier": user.id,
    }
    workflow_providers = dict(
        NotificationSettingProvider.objects.filter(
            **user_scope, type=NotificationSettingEnum.WORKFLOW.value
        ).values_list("provider", "value")
    )
    for provider in PERSONAL_NOTIFICATION_PROVIDERS:
        if provider in workflow_providers:
            NotificationSettingProvider.objects.update_or_create(
                **user_scope,
                type=NotificationSettingEnum.INBOX.value,
                provider=provider,
                defaults={"value": workflow_providers[provider]},
            )
        else:
            NotificationSettingProvider.objects.filter(
                **user_scope, type=NotificationSettingEnum.INBOX.value, provider=provider
            ).delete()

    workflow_off = NotificationSettingOption.objects.filter(
        **user_scope,
        type=NotificationSettingEnum.WORKFLOW.value,
        value=NotificationSettingsOptionEnum.NEVER.value,
    ).exists()
    if workflow_off:
        NotificationSettingOption.objects.update_or_create(
            **user_scope,
            type=NotificationSettingEnum.INBOX_ASSIGNMENTS.value,
            defaults={"value": NotificationSettingsOptionEnum.NEVER.value},
        )
    else:
        NotificationSettingOption.objects.filter(
            **user_scope, type=NotificationSettingEnum.INBOX_ASSIGNMENTS.value
        ).delete()
