from dataclasses import replace
from datetime import datetime
from unittest.mock import Mock, patch

import pytest
from slack_sdk.models.blocks import (
    ActionsBlock,
    ButtonElement,
    HeaderBlock,
    LinkButtonElement,
    MarkdownBlock,
    MarkdownTextObject,
    PlainTextObject,
    SectionBlock,
)
from slack_sdk.models.metadata import EntityMetadata, EventAndEntityMetadata
from slack_sdk.web import SlackResponse

from sentry.constants import ObjectStatus
from sentry.incidents.models.incident import IncidentStatus
from sentry.incidents.typings.metric_detector import OpenPeriodContext
from sentry.integrations.slack.message_builder.routing import (
    SlackActionTracking,
    decode_action_id,
    encode_action_id,
)
from sentry.integrations.slack.message_builder.types import SlackAction
from sentry.integrations.slack.utils.errors import TypedSlackApiError
from sentry.integrations.types import IntegrationProviderSlug
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.notifications.platform.provider import (
    NotificationProviderError,
    SendFailure,
    SendFailureStatus,
    SendSuccessResult,
)
from sentry.notifications.platform.slack.provider import (
    SlackNotificationProvider,
    SlackRenderable,
    SlackRenderer,
    SlackStagingNotificationProvider,
)
from sentry.notifications.platform.slack.renderers.metric_alert import SlackMetricAlertRenderer
from sentry.notifications.platform.target import (
    GenericNotificationTarget,
    IntegrationNotificationTarget,
)
from sentry.notifications.platform.templates.metric_alert import MetricAlertNotificationData
from sentry.notifications.platform.threading import ThreadContext, ThreadKey
from sentry.notifications.platform.tracking import (
    TRACKING_KILLSWITCH_OPTION_KEY,
    NotificationLinkDecorator,
    NotificationTrackingContext,
)
from sentry.notifications.platform.types import (
    BlockQuoteSection,
    CodeSection,
    MarkdownSection,
    NotificationCategory,
    NotificationProviderKey,
    NotificationRenderedAction,
    NotificationRenderedTemplate,
    NotificationSource,
    NotificationTargetResourceType,
    ParagraphSection,
    PlainTextBlock,
)
from sentry.organizations.services.organization.serial import serialize_organization_summary
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.notifications.platform import MockNotification, MockNotificationTemplate
from sentry.testutils.silo import assume_test_silo_mode


class SlackRendererTest(TestCase):
    def test_default_renderer(self) -> None:
        data = MockNotification(message="test")
        template = MockNotificationTemplate()
        rendered_template = template.render(data)

        rendererable = SlackRenderer.render(
            data=data,
            rendered_template=rendered_template,
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.SLACK
            ),
        )
        rendererable_dict = [block.to_dict() for block in rendererable.get("blocks", [])]

        assert rendererable_dict == [
            {"text": {"text": "Alert: Mock Notification", "type": "plain_text"}, "type": "header"},
            {
                "text": {
                    "text": "test *important* _urgent_ <https://sentry.io/issue/1|View Issue>",
                    "type": "mrkdwn",
                },
                "type": "section",
            },
            {
                "text": {"text": "```raise Exception('test')```", "type": "mrkdwn"},
                "type": "section",
            },
            {
                "text": {"text": ">This is a quoted message", "type": "mrkdwn"},
                "type": "section",
            },
            {
                "elements": [
                    {
                        "text": {"emoji": True, "text": "Visit Sentry", "type": "plain_text"},
                        "type": "button",
                        "url": "https://www.sentry.io",
                        "value": "link_clicked",
                    }
                ],
                "type": "actions",
            },
            {
                "image_url": "https://raw.githubusercontent.com/knobiknows/all-the-bufo/main/all-the-bufo/bufo-pog.png",
                "alt_text": "Bufo Pog",
                "type": "image",
            },
            {
                "elements": [{"text": "Sent via `sentry-alerts`", "type": "mrkdwn"}],
                "type": "context",
            },
        ]

    def test_default_renderer_truncates_text_to_slack_limits(self) -> None:
        data = MockNotification(message="test")
        long_text = "x" * 5000
        rendered_template = NotificationRenderedTemplate(
            subject=[PlainTextBlock(text=long_text)],
            body=[
                ParagraphSection(blocks=[PlainTextBlock(text=long_text)]),
                CodeSection(blocks=[PlainTextBlock(text=long_text)]),
                BlockQuoteSection(blocks=[PlainTextBlock(text=long_text)]),
            ],
        )

        renderable = SlackRenderer.render(
            data=data,
            rendered_template=rendered_template,
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.SLACK
            ),
        )
        # to_dict() runs slack_sdk's validation, which raises on over-length text
        header, paragraph, code, quote = [block.to_dict() for block in renderable["blocks"]]

        assert len(header["text"]["text"]) == 150
        assert len(paragraph["text"]["text"]) == 3000
        assert len(code["text"]["text"]) == 3000
        assert code["text"]["text"].startswith("```")
        assert code["text"]["text"].endswith("...```")
        assert len(quote["text"]["text"]) == 3000
        assert quote["text"]["text"].startswith(">")

    def test_markdown_section(self) -> None:
        markdown = "**@Jane Doe** take a look"

        [block] = SlackRenderer._render_body(
            [MarkdownSection(blocks=[PlainTextBlock(text=markdown)])]
        )

        assert block == MarkdownBlock(text=markdown)

    def test_markdown_section_truncates_to_slack_limit(self) -> None:
        [block] = SlackRenderer._render_body(
            [MarkdownSection(blocks=[PlainTextBlock(text="x" * 13000)])]
        )

        # to_dict() runs slack_sdk's validation, which raises on over-length text
        assert len(block.to_dict()["text"]) == MarkdownBlock.text_max_length

    def test_default_renderer_caps_block_count(self) -> None:
        data = MockNotification(message="test")
        rendered_template = NotificationRenderedTemplate(
            subject=[PlainTextBlock(text="Subject")],
            body=[ParagraphSection(blocks=[PlainTextBlock(text=f"line {i}")]) for i in range(60)],
            actions=[NotificationRenderedAction(label="Visit", link="https://sentry.io")],
            footer=[PlainTextBlock(text="Footer")],
        )

        renderable = SlackRenderer.render(
            data=data,
            rendered_template=rendered_template,
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.SLACK
            ),
        )
        blocks = renderable["blocks"]

        assert len(blocks) == 50
        assert isinstance(blocks[0], HeaderBlock)
        # 47 body slots: 46 kept lines plus the omitted-count line for the other 14.
        assert blocks[46].to_dict()["text"]["text"] == "line 45"
        assert blocks[47].to_dict()["elements"][0]["text"] == "_…and 14 more_"
        assert isinstance(blocks[-2], ActionsBlock)
        assert blocks[-1].to_dict()["elements"][0]["text"] == "Footer"


class SlackNotificationProviderTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, self.org_integration = self.create_provider_integration_for(
            provider=IntegrationProviderSlug.SLACK,
            organization=self.organization,
            user=self.user,
            name="test-slack",
            metadata={"domain_name": "test-workspace.slack.com"},
        )

    def test_basic_fields(self) -> None:
        provider = SlackNotificationProvider()
        assert provider.key == NotificationProviderKey.SLACK
        assert provider.target_class == IntegrationNotificationTarget
        assert provider.target_resource_types == [
            NotificationTargetResourceType.CHANNEL,
            NotificationTargetResourceType.DIRECT_MESSAGE,
        ]

    def test_is_available(self) -> None:
        assert SlackNotificationProvider.is_available() is False
        assert (
            SlackNotificationProvider.is_available(
                organization=serialize_organization_summary(self.organization)
            )
            is False
        )

    def test_staging_resolves_slack_renderers(self) -> None:
        data = MetricAlertNotificationData(
            group_id=1,
            organization_id=self.organization.id,
            notification_uuid="test-uuid",
            action_id=1,
            open_period_context=OpenPeriodContext(id=1, date_started=datetime(2024, 1, 1)),
            new_status=IncidentStatus.CRITICAL.value,
            title="Critical: Example Alert",
            title_link="https://sentry.io",
            text="123 events in the last 5 minutes",
        )
        assert (
            SlackStagingNotificationProvider.get_renderer(data=data)
            is SlackNotificationProvider.get_renderer(data=data)
            is SlackMetricAlertRenderer
        )


class SlackNotificationProviderTrackActionsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.context = NotificationTrackingContext(
            source=NotificationSource.SEER_AUTOFIX_UPDATE,
            provider=NotificationProviderKey.SLACK,
            category=NotificationCategory.SEER,
            notification_uuid="6f3c9a52-1b9e-4b1f-9d8e-2a4c5e6f7a8b",
            organization_id=self.organization.id,
        )
        self.tracking = SlackActionTracking(
            notification_uuid="6f3c9a52-1b9e-4b1f-9d8e-2a4c5e6f7a8b",
            source=NotificationSource.SEER_AUTOFIX_UPDATE,
        )

    def _action_id(self, action: SlackAction) -> str:
        return encode_action_id(
            action=action, organization_id=self.organization.id, project_id=self.project.id
        )

    def _view_pr_action_id(
        self, pr_number: int, tracking: SlackActionTracking | None = None
    ) -> str:
        return encode_action_id(
            action=SlackAction.SEER_AUTOFIX_VIEW_PR,
            organization_id=self.organization.id,
            project_id=self.project.id,
            suffix=str(pr_number),
            tracking=tracking,
        )

    def _button_action_ids(self, renderable: SlackRenderable) -> list[str | None]:
        actions = renderable["blocks"][0]
        assert isinstance(actions, ActionsBlock)
        return [
            element.action_id for element in actions.elements if isinstance(element, ButtonElement)
        ]

    def _renderable(self) -> SlackRenderable:
        return SlackRenderable(
            blocks=[
                ActionsBlock(
                    elements=[
                        LinkButtonElement(
                            text="View in Sentry",
                            url=f"https://sentry.io/issues/1/?referrer=seer-autofix-update-slack&notification_uuid={self.context.notification_uuid}",
                            action_id=self._action_id(SlackAction.SEER_AUTOFIX_VIEW_IN_SENTRY),
                        ),
                        LinkButtonElement(
                            text="View PR (#123)",
                            url="https://github.com/org/repo/pull/123",
                            action_id=self._view_pr_action_id(123),
                        ),
                        LinkButtonElement(
                            text="View PR (#456)",
                            url="https://github.com/org/repo/pull/456",
                            action_id=self._view_pr_action_id(456),
                        ),
                        ButtonElement(
                            text="Fix with Seer",
                            action_id=self._action_id(SlackAction.SEER_AUTOFIX_START),
                        ),
                        ButtonElement(text="Cancel", value="ignore"),
                        ButtonElement(text="Unknown", action_id="not_a_slack_action::1"),
                        ButtonElement(text="Unrouted", action_id=SlackAction.SEER_AUTOFIX_START),
                    ]
                )
            ],
            attachments=[
                {
                    "blocks": [
                        {
                            "type": "actions",
                            "elements": [
                                {
                                    "type": "button",
                                    "action_id": self._action_id(
                                        SlackAction.SEER_INVESTIGATION_START
                                    ),
                                }
                            ],
                        }
                    ]
                }
            ],
            text="Seer",
        )

    def test_tracks_callback_buttons(self) -> None:
        renderable = self._renderable()

        tracked = SlackNotificationProvider.track_actions(
            renderable=renderable, context=self.context
        )

        assert tracked == {
            SlackAction.SEER_AUTOFIX_VIEW_PR,
            SlackAction.SEER_AUTOFIX_START,
            SlackAction.SEER_INVESTIGATION_START,
        }
        assert self._button_action_ids(renderable) == [
            self._action_id(SlackAction.SEER_AUTOFIX_VIEW_IN_SENTRY),
            self._view_pr_action_id(123, tracking=self.tracking),
            self._view_pr_action_id(456, tracking=self.tracking),
            encode_action_id(
                action=SlackAction.SEER_AUTOFIX_START,
                organization_id=self.organization.id,
                project_id=self.project.id,
                tracking=self.tracking,
            ),
            None,
            "not_a_slack_action::1",
            SlackAction.SEER_AUTOFIX_START,
        ]
        investigate = renderable["attachments"][0]["blocks"][0]["elements"][0]
        assert decode_action_id(investigate["action_id"]).tracking == self.tracking

    def test_tracks_nothing_when_source_is_killswitched(self) -> None:
        renderable = self._renderable()

        with override_options(
            {TRACKING_KILLSWITCH_OPTION_KEY: [NotificationSource.SEER_AUTOFIX_UPDATE]}
        ):
            tracked = SlackNotificationProvider.track_actions(
                renderable=renderable, context=self.context
            )

        assert tracked == set()
        assert self._button_action_ids(renderable)[3] == self._action_id(
            SlackAction.SEER_AUTOFIX_START
        )

    def test_tracks_nothing_without_a_notification_uuid(self) -> None:
        renderable = self._renderable()
        context = replace(self.context, notification_uuid=None)

        tracked = SlackNotificationProvider.track_actions(renderable=renderable, context=context)

        assert tracked == set()

    def test_tracks_link_button_to_a_link_tracked_for_another_notification(self) -> None:
        action_id = self._action_id(SlackAction.SEER_AUTOFIX_VIEW_IN_SENTRY)
        renderable = SlackRenderable(
            blocks=[
                ActionsBlock(
                    elements=[
                        LinkButtonElement(
                            text="View in Sentry",
                            url="https://sentry.io/issues/1/?notification_uuid=other",
                            action_id=action_id,
                        )
                    ]
                )
            ],
            text="Seer",
        )

        tracked = SlackNotificationProvider.track_actions(
            renderable=renderable, context=self.context
        )

        assert tracked == {SlackAction.SEER_AUTOFIX_VIEW_IN_SENTRY}
        [tracked_action_id] = self._button_action_ids(renderable)
        assert tracked_action_id is not None
        assert decode_action_id(tracked_action_id).tracking == self.tracking


class SlackNotificationProviderSendTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, self.org_integration = self.create_provider_integration_for(
            provider=IntegrationProviderSlug.SLACK,
            organization=self.organization,
            user=self.user,
            name="test-slack",
            metadata={"domain_name": "test-workspace.slack.com"},
        )

    def _create_target(self, resource_id: str = "C1234567890") -> IntegrationNotificationTarget:
        target = IntegrationNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_id=resource_id,
            resource_type=NotificationTargetResourceType.CHANNEL,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )
        return target

    def _create_renderable(self) -> SlackRenderable:
        return SlackRenderable(
            blocks=[
                HeaderBlock(text=PlainTextObject(text="Test Notification")),
                SectionBlock(text=MarkdownTextObject(text="This is a test message")),
            ],
            text="Test Notification",
        )

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_success(self, mock_slack_client: Mock) -> None:
        """Test successful message sending returns SendResult"""
        mock_client_instance = mock_slack_client.return_value
        mock_client_instance.chat_postMessage.return_value = SlackResponse(
            client=mock_client_instance,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": True, "ts": "1234567890.123456"},
            headers={},
            status_code=200,
        )

        target = self._create_target()
        renderable = self._create_renderable()

        result = SlackNotificationProvider.send(target=target, renderable=renderable)

        assert isinstance(result, SendSuccessResult)
        assert result.provider_message_id == "1234567890.123456"
        assert result.is_threaded is False
        mock_client_instance.chat_postMessage.assert_called_once_with(
            channel="C1234567890",
            blocks=renderable["blocks"],
            text=renderable["text"],
            attachments=None,
            metadata=None,
            unfurl_links=False,
            unfurl_media=False,
        )

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_halts_when_org_integration_disabled(self, mock_slack_client: Mock) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org_integration.update(status=ObjectStatus.DISABLED)

        result = SlackNotificationProvider.send(
            target=self._create_target(), renderable=self._create_renderable()
        )

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT
        assert isinstance(result.exception, IntegrationConfigurationError)
        mock_slack_client.return_value.chat_postMessage.assert_not_called()

    def test_send_invalid_target_class(self) -> None:
        """Test send fails with invalid target class"""

        target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_id="test@example.com",
            resource_type=NotificationTargetResourceType.EMAIL,
        )
        renderable = self._create_renderable()

        with pytest.raises(
            NotificationProviderError,
            match="Target 'GenericNotificationTarget' is not a valid dataclass for SlackNotificationProvider",
        ):
            SlackNotificationProvider.send(target=target, renderable=renderable)

    def test_send_halts_when_integration_is_gone(self) -> None:
        target = IntegrationNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_id="C1234567890",
            resource_type=NotificationTargetResourceType.CHANNEL,
            integration_id=99999,
            organization_id=self.organization.id,
        )

        result = SlackNotificationProvider.send(target=target, renderable=self._create_renderable())

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_to_direct_message(self, mock_slack_client: Mock) -> None:
        """Test sending message to direct message (user)"""
        mock_client_instance = mock_slack_client.return_value
        mock_client_instance.chat_postMessage.return_value = SlackResponse(
            client=mock_client_instance,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": True, "ts": "1234567890.123456"},
            headers={},
            status_code=200,
        )

        target = IntegrationNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_id="U1234567890",  # User ID format
            resource_type=NotificationTargetResourceType.DIRECT_MESSAGE,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )
        renderable = self._create_renderable()

        SlackNotificationProvider.send(target=target, renderable=renderable)

        mock_client_instance.chat_postMessage.assert_called_once_with(
            channel="U1234567890",
            blocks=renderable["blocks"],
            text=renderable["text"],
            attachments=None,
            metadata=None,
            unfurl_links=False,
            unfurl_media=False,
        )


class SlackNotificationProviderThreadingTest(TestCase):
    """Tests for _send_with_threading and threading-related send behavior."""

    def setUp(self) -> None:
        super().setUp()
        self.integration, self.org_integration = self.create_provider_integration_for(
            provider=IntegrationProviderSlug.SLACK,
            organization=self.organization,
            user=self.user,
            name="test-slack",
            metadata={"domain_name": "test-workspace.slack.com"},
        )
        self.thread_key = ThreadKey(
            key_type=NotificationSource.ERROR_ALERT,
            key_data={"action_id": "123", "group_id": "456"},
        )

    def _create_target(self, resource_id: str = "C1234567890") -> IntegrationNotificationTarget:
        return IntegrationNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_id=resource_id,
            resource_type=NotificationTargetResourceType.CHANNEL,
            integration_id=self.integration.id,
            organization_id=self.organization.id,
        )

    def _create_renderable(self) -> SlackRenderable:
        return SlackRenderable(
            blocks=[
                HeaderBlock(text=PlainTextObject(text="Test Notification")),
                SectionBlock(text=MarkdownTextObject(text="This is a test message")),
            ],
            text="Test Notification",
        )

    def _create_existing_thread(
        self, thread_identifier: str = "1111111111.111111"
    ) -> NotificationThread:
        from sentry.notifications.platform.threading import ThreadingConfig, ThreadingService

        config: ThreadingConfig = {
            "key_type": NotificationSource.ERROR_ALERT,
            "key_data": {"rule_fire_history_id": 123, "rule_action_uuid": "abc-123"},
            "provider_key": NotificationProviderKey.SLACK,
            "target_id": "C1234567890",
            "thread_identifier": thread_identifier,
            "provider_data": None,
        }
        thread, _ = ThreadingService.store_new_thread(
            threading_config=config,
            external_message_id="first_msg_id",
        )
        return thread

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_with_thread_context_existing_thread(self, mock_slack_client: Mock) -> None:
        """When thread_context has an existing thread, thread_ts is passed to the Slack API."""
        mock_client_instance = mock_slack_client.return_value
        mock_client_instance.chat_postMessage.return_value = SlackResponse(
            client=mock_client_instance,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": True, "ts": "2222222222.222222"},
            headers={},
            status_code=200,
        )

        existing_thread = self._create_existing_thread(thread_identifier="1111111111.111111")

        target = self._create_target()
        renderable = self._create_renderable()
        thread_context = ThreadContext(
            thread_key=self.thread_key,
            thread=existing_thread,
        )

        result = SlackNotificationProvider.send(
            target=target, renderable=renderable, thread_context=thread_context
        )

        assert isinstance(result, SendSuccessResult)
        assert result.provider_message_id == "2222222222.222222"

        mock_client_instance.chat_postMessage.assert_called_once_with(
            channel="C1234567890",
            blocks=renderable["blocks"],
            text=renderable["text"],
            thread_ts="1111111111.111111",
            attachments=None,
            metadata=None,
            unfurl_links=False,
            unfurl_media=False,
        )

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_with_thread_context_reply_broadcast(self, mock_slack_client: Mock) -> None:
        """When reply_broadcast=True, it is passed to the Slack API."""
        mock_client_instance = mock_slack_client.return_value
        mock_client_instance.chat_postMessage.return_value = SlackResponse(
            client=mock_client_instance,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": True, "ts": "2222222222.222222"},
            headers={},
            status_code=200,
        )

        existing_thread = self._create_existing_thread(thread_identifier="1111111111.111111")

        target = self._create_target()
        renderable = self._create_renderable()
        thread_context = ThreadContext(
            thread_key=self.thread_key,
            thread=existing_thread,
            reply_broadcast=True,
        )

        result = SlackNotificationProvider.send(
            target=target, renderable=renderable, thread_context=thread_context
        )

        assert isinstance(result, SendSuccessResult)
        assert result.provider_message_id == "2222222222.222222"
        mock_client_instance.chat_postMessage.assert_called_once_with(
            channel="C1234567890",
            blocks=renderable["blocks"],
            text=renderable["text"],
            thread_ts="1111111111.111111",
            reply_broadcast=True,
            attachments=None,
            metadata=None,
            unfurl_links=False,
            unfurl_media=False,
        )

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_with_thread_context_no_existing_thread(self, mock_slack_client: Mock) -> None:
        """When thread_context.thread is None (first message), sends without thread_ts."""
        mock_client_instance = mock_slack_client.return_value
        mock_client_instance.chat_postMessage.return_value = SlackResponse(
            client=mock_client_instance,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": True, "ts": "3333333333.333333"},
            headers={},
            status_code=200,
        )

        target = self._create_target()
        renderable = self._create_renderable()
        thread_context = ThreadContext(
            thread_key=self.thread_key,
            thread=None,
        )

        result = SlackNotificationProvider.send(
            target=target, renderable=renderable, thread_context=thread_context
        )

        assert isinstance(result, SendSuccessResult)
        assert result.provider_message_id == "3333333333.333333"
        mock_client_instance.chat_postMessage.assert_called_once_with(
            channel="C1234567890",
            blocks=renderable["blocks"],
            text=renderable["text"],
            attachments=None,
            metadata=None,
            unfurl_links=False,
            unfurl_media=False,
        )

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_with_threading_keeps_dm_channel_and_work_object(
        self, mock_slack_client: Mock
    ) -> None:
        mock_client_instance = mock_slack_client.return_value
        mock_client_instance.chat_postMessage.return_value = SlackResponse(
            client=mock_client_instance,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": True, "ts": "3333333333.333333", "channel": "D1234567890"},
            headers={},
            status_code=200,
        )
        metadata = EventAndEntityMetadata(
            entities=[
                EntityMetadata(
                    entity_type="slack#/entities/item",
                    entity_payload={},
                    external_ref={"id": "1"},
                    url="https://example.sentry.io/inbox/notebook/1/?referrer=notebook-slack",
                )
            ]
        )
        renderable: SlackRenderable = {
            **self._create_renderable(),
            "metadata": metadata,
            "unfurl_links": True,
        }

        result = SlackNotificationProvider.send(
            target=self._create_target(resource_id="U1234567890"),
            renderable=renderable,
            thread_context=ThreadContext(thread_key=self.thread_key, thread=None),
        )

        assert isinstance(result, SendSuccessResult)
        assert result.thread_provider_data == {
            "channel_id": "D1234567890",
            "work_object_url": "https://example.sentry.io/inbox/notebook/1/?referrer=notebook-slack",
        }
        mock_client_instance.chat_postMessage.assert_called_once_with(
            channel="U1234567890",
            blocks=renderable["blocks"],
            text=renderable["text"],
            attachments=None,
            metadata=metadata,
            unfurl_links=True,
            unfurl_media=False,
        )

    @patch("sentry.integrations.slack.integration.SlackSdkClient")
    def test_send_with_threading_slack_api_error(self, mock_slack_client: Mock) -> None:
        """On SlackApiError, SendResult contains error details."""
        mock_client_instance = mock_slack_client.return_value
        error_response = SlackResponse(
            client=mock_client_instance,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": False, "error": "channel_not_found"},
            headers={},
            status_code=400,
        )
        mock_client_instance.chat_postMessage.side_effect = TypedSlackApiError(
            message="channel_not_found", response=error_response
        )

        target = self._create_target()
        renderable = self._create_renderable()
        thread_context = ThreadContext(
            thread_key=self.thread_key,
            thread=None,
        )

        result = SlackNotificationProvider.send(
            target=target, renderable=renderable, thread_context=thread_context
        )

        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT
        assert result.error_code == 400
        assert result.exception is not None
        assert "channel_not_found" in str(result.exception)
