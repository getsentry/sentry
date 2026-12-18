from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.models.group import Group
from sentry.notifications.platform.email.provider import EmailRenderable
from sentry.notifications.platform.registry import renderer_registry
from sentry.notifications.platform.renderer import NotificationRenderer
from sentry.notifications.platform.templates.issue import IssueNotificationData
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.notifications.types import ActionTargetType, FallthroughChoiceType
from sentry.types.actor import Actor, ActorType
from sentry.utils.http import absolute_uri
from sentry.workflow_engine.tasks.utils import fetch_event

# The Sentry links in the legacy issue alert email context, besides each rule's `status_url`. The
# unsubscribe link is left alone: it's a signed link that isn't an engagement with the alert.
TRACKED_CONTEXT_LINKS = (
    "link",
    "issue_replays_url",
    "notification_settings_link",
    "slack_link",
)


@renderer_registry.register(NotificationProviderKey.EMAIL, sources=[NotificationSource.ISSUE])
class IssueEmailRenderer(NotificationRenderer[EmailRenderable]):
    """
    Builds the same email as the legacy issue alert email, from its templates and context.
    """

    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> EmailRenderable:
        if not isinstance(data, IssueNotificationData) or data.email_recipient is None:
            raise ValueError(f"IssueEmailRenderer does not support {data.__class__.__name__}")

        from sentry.mail.notifications import get_builder_args_from_context, get_context
        from sentry.notifications.notifications.rules import AlertRuleNotification
        from sentry.plugins.base.structs import Notification
        from sentry.utils.email import MessageBuilder

        recipient = data.email_recipient
        group = Group.objects.get_from_cache(id=data.group_id)
        fetched = fetch_event(data.event_id, group.project_id) if data.event_id else None
        if fetched is None:
            raise ValueError(f"Event not found for issue alert email: {data.event_id}")
        event = fetched.for_group(group)
        if data.occurrence_id:
            event.occurrence = IssueOccurrence.fetch(data.occurrence_id, group.project_id)

        notification = AlertRuleNotification(
            Notification(
                event=event, rules=[rule.to_notification_origin() for rule in recipient.rules]
            ),
            ActionTargetType(recipient.target_type),
            recipient.target_identifier,
            (
                FallthroughChoiceType(recipient.fallthrough_choice)
                if recipient.fallthrough_choice
                else None
            ),
            notification_uuid=data.notification_uuid,
        )
        context = cls._decorate_links(
            get_context(
                notification,
                Actor(id=recipient.user_id, actor_type=ActorType.USER),
                notification.get_context(),
                {},
            ),
            link_decorator,
        )
        # MessageBuilder adds the same GroupEmailThread, List-Id, and Reply-To headers as legacy.
        return MessageBuilder(**get_builder_args_from_context(notification, context)).build(
            to=recipient.email
        )

    @classmethod
    def _decorate_links(
        cls, context: Mapping[str, Any], link_decorator: NotificationLinkDecorator
    ) -> dict[str, Any]:
        """
        The service only decorates links for default renderers, so the Sentry links in the legacy
        context get the platform's tracking params here, replacing their legacy `referrer`.
        """
        decorated = dict(context)
        for key in TRACKED_CONTEXT_LINKS:
            if url := decorated.get(key):
                decorated[key] = link_decorator.decorate_url(url)
        # A rule's `status_url` is a path, which the template makes absolute. It's made absolute
        # here first, since only absolute Sentry URLs are decorated.
        decorated["rules"] = [
            replace(rule, status_url=link_decorator.decorate_url(absolute_uri(rule.status_url)))
            for rule in decorated.get("rules", [])
        ]
        return decorated
