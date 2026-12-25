from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping, MutableMapping
from typing import TYPE_CHECKING, Annotated, Any, TypedDict, TypeGuard

from sentry import features
from sentry.apidocs.descriptions import ApiDescription
from sentry.integrations.types import PERSONAL_NOTIFICATION_PROVIDERS, ExternalProviderEnum
from sentry.notifications.defaults import (
    DEFAULT_ENABLED_PROVIDERS_VALUES,
    NOTIFICATION_SETTINGS_TYPE_DEFAULTS,
)
from sentry.notifications.models.notificationsettingoption import NotificationSettingOption
from sentry.notifications.models.notificationsettingprovider import NotificationSettingProvider
from sentry.notifications.types import (
    INBOX_NOTIFICATION_SETTINGS,
    SUBSCRIPTION_REASON_MAP,
    VALID_VALUES_FOR_KEY,
    GroupSubscriptionReason,
    NotificationScopeEnum,
    NotificationSettingEnum,
    NotificationSettingsOptionEnum,
)
from sentry.types.actor import Actor
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.service import user_service

if TYPE_CHECKING:
    from sentry.models.group import Group
    from sentry.models.team import Team
    from sentry.users.models.user import User

logger = logging.getLogger(__name__)


def get_providers_for_type(type: NotificationSettingEnum) -> list[str]:
    """The providers a user can choose to receive this type of notification from."""
    return [
        provider
        for provider in PERSONAL_NOTIFICATION_PROVIDERS
        # Push only sends inbox notifications, and is set for all of their categories at once.
        if provider != ExternalProviderEnum.PUSH.value or type == NotificationSettingEnum.INBOX
    ]


def get_default_for_provider(
    type: NotificationSettingEnum,
    provider: ExternalProviderEnum,
) -> NotificationSettingsOptionEnum:
    if provider == ExternalProviderEnum.PUSH:
        return (
            NotificationSettingsOptionEnum.ALWAYS
            if type == NotificationSettingEnum.INBOX
            else NotificationSettingsOptionEnum.NEVER
        )

    # check if the provider is enable in our defaults and that the type exists as an enum
    if (
        provider.value not in DEFAULT_ENABLED_PROVIDERS_VALUES
        or type not in NotificationSettingEnum
    ):
        return NotificationSettingsOptionEnum.NEVER

    # TODO(Steve): Make sure that all keys are present in NOTIFICATION_SETTINGS_TYPE_DEFAULTS
    if type not in NOTIFICATION_SETTINGS_TYPE_DEFAULTS:
        return NotificationSettingsOptionEnum.NEVER

    # An Inbox category only decides whether to notify. Email vs. Slack is chosen once for all of
    # Inbox, on the `inbox` setting, so a category's own email and Slack are always on. Otherwise a
    # category that starts off, like team assignments, would still send nothing once turned on.
    if type in INBOX_NOTIFICATION_SETTINGS and type != NotificationSettingEnum.INBOX:
        return NotificationSettingsOptionEnum.ALWAYS

    # special case to disable reports for non-email providers
    if (
        type == NotificationSettingEnum.REPORTS
        and provider.value != ExternalProviderEnum.EMAIL.value
    ):
        # Reports are only sent to email
        return NotificationSettingsOptionEnum.NEVER

    return NOTIFICATION_SETTINGS_TYPE_DEFAULTS[type]


def get_type_defaults() -> Mapping[NotificationSettingEnum, NotificationSettingsOptionEnum]:
    # this tells us what the default value is for each notification type
    type_defaults = {}
    for notification_type, default in NOTIFICATION_SETTINGS_TYPE_DEFAULTS.items():
        # for the given notification type, figure out what the default value is
        type_defaults[notification_type] = default
    return type_defaults


def validate(type: NotificationSettingEnum, value: NotificationSettingsOptionEnum) -> bool:
    """:returns boolean. True if the "value" is valid for the "type"."""
    return value in VALID_VALUES_FOR_KEY.get(type, {})


class SubscriptionDetails(TypedDict, total=False):
    disabled: Annotated[
        bool, ApiDescription("Whether the requesting user turned off notifications for the issue")
    ]
    reason: Annotated[
        str,
        ApiDescription(
            "Why the requesting user is subscribed: commented, assigned, bookmarked, changed_status, mentioned or unknown"
        ),
    ]


def get_subscription_from_attributes(
    attrs: Mapping[str, Any],
) -> tuple[bool, SubscriptionDetails | None]:
    subscription_details: SubscriptionDetails | None = None
    is_disabled, is_subscribed, subscription = attrs["subscription"]
    if is_disabled:
        subscription_details = {"disabled": True}
    elif subscription and subscription.is_active:
        subscription_details = {
            "reason": SUBSCRIPTION_REASON_MAP.get(subscription.reason, "unknown")
        }

    return is_subscribed, subscription_details


def collect_groups_by_project(groups: Iterable[Group]) -> Mapping[int, set[Group]]:
    """
    Collect all of the projects to look up, and keep a set of groups that are
    part of that project. (Note that the common -- but not only -- case here is
    that all groups are part of the same project.)
    """
    projects = defaultdict(set)
    for group in groups:
        projects[group.project_id].add(group)
    return projects


def get_reason_context(extra_context: Mapping[str, Any]) -> MutableMapping[str, str]:
    """Get user-specific context. Do not call get_context() here."""
    reason = extra_context.get("reason", 0)
    return {
        "reason": GroupSubscriptionReason.descriptions.get(reason, "are subscribed to this issue")
    }


def recipient_is_user(
    recipient: Actor | Team | RpcUser | User,
) -> TypeGuard[Actor | RpcUser | User]:
    from sentry.users.models.user import User

    if isinstance(recipient, Actor) and recipient.is_user:
        return True
    return isinstance(recipient, (RpcUser, User))


def recipient_is_team(recipient: Actor | Team | RpcUser | User) -> TypeGuard[Actor | Team]:
    from sentry.models.team import Team

    if isinstance(recipient, Actor) and recipient.is_team:
        return True
    return isinstance(recipient, Team)


def _can_see_inbox_settings(user: User) -> bool:
    # Inbox settings are per user but the flag is per organization, so a user sees them as soon
    # as any of their organizations has Inbox.
    return any(
        features.has("organizations:universal-inbox", organization, actor=user)
        for organization in user_service.get_organizations(user_id=user.id)
    )


def copy_workflow_settings_to_inbox(user: User, *, type: str, scope_type: str) -> None:
    """
    After a save of user-level issue workflow settings, copies them to the user's Inbox settings
    if the user can't see Inbox settings yet: the email/Slack choices become their Inbox delivery
    methods, and turning issue workflow off turns Inbox assignments off. This keeps up to date what
    the notifications migrations 0022_backfill_inbox_delivery_methods and
    0023_backfill_inbox_assignments_from_workflow copied once. Once a user can see their Inbox
    settings, issue workflow saves stop changing them.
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
    for provider in get_providers_for_type(NotificationSettingEnum.WORKFLOW):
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
