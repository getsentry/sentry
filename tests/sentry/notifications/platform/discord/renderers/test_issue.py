from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

from sentry.integrations.discord.message_builder import LEVEL_TO_COLOR
from sentry.integrations.types import ExternalProviders
from sentry.models.group import Group
from sentry.notifications.additional_attachment_manager import discord_attachment_manager
from sentry.notifications.platform.discord.provider import (
    DiscordNotificationProvider,
    DiscordRenderable,
)
from sentry.notifications.platform.discord.renderers.issue import IssueDiscordRenderer
from sentry.notifications.platform.templates.issue import (
    IssueNotificationData,
    SerializableRuleProxy,
)
from sentry.notifications.platform.tracking import (
    TRACKING_KILLSWITCH_OPTION_KEY,
    NotificationLinkDecorator,
)
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.services.eventstore.models import Event
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.notifications.platform import MockNotification


def render_issue(
    data: NotificationData, rendered_template: NotificationRenderedTemplate
) -> DiscordRenderable:
    return IssueDiscordRenderer.render(
        data=data,
        rendered_template=rendered_template,
        link_decorator=NotificationLinkDecorator(
            data=data, provider=NotificationProviderKey.DISCORD
        ),
    )


@override_options({TRACKING_KILLSWITCH_OPTION_KEY: [NotificationSource.ISSUE]})
class IssueDiscordRendererTest(TestCase):
    def _create_data(
        self,
        *,
        tags: list[str] | None = None,
        event_data: dict[str, Any] | None = None,
        rule: SerializableRuleProxy | None = None,
        integration_id: int | None = None,
    ) -> tuple[IssueNotificationData, Event, Group]:
        event = self.store_event(
            data=event_data or {"message": "test event"},
            project_id=self.project.id,
        )
        group = event.group
        assert group is not None

        data = IssueNotificationData(
            organization_id=1,
            group_id=group.id,
            event_id=event.event_id,
            notification_uuid="test-uuid",
            tags=tags,
            rule=rule or SerializableRuleProxy(label="Test Detector", workflow_id=1),
            integration_id=integration_id,
        )

        return data, event, group

    def test_render_raises_on_invalid_data(self) -> None:
        from sentry.notifications.platform.templates.seer import SeerAutofixError

        invalid_data = SeerAutofixError(organization_id=1, error_message="test")
        rendered_template = NotificationRenderedTemplate(subject="test", body=[])

        with pytest.raises(ValueError, match="does not support"):
            render_issue(
                data=invalid_data,
                rendered_template=rendered_template,
            )

    def test_render_produces_message(self) -> None:
        data, event, group = self._create_data()
        rendered_template = NotificationRenderedTemplate(subject="Issue Alert", body=[])

        result = render_issue(
            data=data,
            rendered_template=rendered_template,
        )

        assert isinstance(result, dict)
        assert "content" in result
        assert "embeds" in result
        assert "components" in result
        assert len(result["embeds"]) == 1
        assert len(result["components"]) >= 1

        embed = result["embeds"][0]
        assert embed.get("title") == "test event"
        url = embed.get("url")
        assert (
            url is not None
            and f"{self.organization.slug}/issues/{group.id}/?referrer=discord&notification_uuid=test-uuid&workflow_id=1&alert_type=issue"
            in url
        )
        color = embed.get("color")
        assert color is not None and color == LEVEL_TO_COLOR["error"]
        footer = embed.get("footer")
        assert footer is not None and footer == {
            "text": f"{group.qualified_short_id} via Test Detector"
        }

    def test_render_with_tags(self) -> None:
        data, _, _ = self._create_data(
            tags=["level"],
            event_data={"message": "tagged event", "level": "error"},
        )
        rendered_template = NotificationRenderedTemplate(subject="Issue Alert", body=[])

        result = render_issue(
            data=data,
            rendered_template=rendered_template,
        )

        assert isinstance(result, dict)
        embed = result["embeds"][0]
        assert "fields" in embed
        fields = embed["fields"]
        assert any(f["name"] == "level" for f in fields)

    def test_render_test_notification_uses_generic_issue_link(self) -> None:
        data, _, group = self._create_data(
            rule=SerializableRuleProxy(label="Test Detector", legacy_rule_id=-1)
        )

        result = render_issue(
            data=data,
            rendered_template=NotificationRenderedTemplate(subject="Issue Alert", body=[]),
        )

        assert (
            result["embeds"][0]["url"]
            == f"http://testserver/organizations/{self.organization.slug}/issues/{group.id}/?referrer=discord&notification_uuid=test-uuid"
        )

    def test_render_appends_additional_attachment(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="discord", external_id="discord-guild"
        )
        data, _, _ = self._create_data(integration_id=integration.id)
        attachment = {"title": "Extra", "description": "Additional content"}

        with mock.patch.dict(
            discord_attachment_manager.attachment_generators,
            {ExternalProviders.DISCORD: lambda integration, organization: [attachment]},
        ):
            result = render_issue(
                data=data,
                rendered_template=NotificationRenderedTemplate(subject="Issue Alert", body=[]),
            )

        assert len(result["embeds"]) == 2
        assert result["embeds"][-1] == attachment

    def test_source(self) -> None:
        data = IssueNotificationData(
            organization_id=1,
            group_id=self.group.id,
            rule=SerializableRuleProxy(label="Test Detector", workflow_id=1),
        )
        assert data.source == NotificationSource.ISSUE


class IssueAlertProviderDispatchTest(TestCase):
    def test_provider_returns_issue_renderer(self) -> None:
        data = IssueNotificationData(
            organization_id=1,
            group_id=self.group.id,
            rule=SerializableRuleProxy(label="Test Detector", workflow_id=1),
        )
        renderer = DiscordNotificationProvider.get_renderer(data=data)
        assert renderer is IssueDiscordRenderer

    def test_provider_returns_default_for_unregistered_source(self) -> None:
        data = MockNotification(message="test")
        renderer = DiscordNotificationProvider.get_renderer(data=data)
        assert renderer is DiscordNotificationProvider.default_renderer
