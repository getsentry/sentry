from unittest.mock import patch

import meteorjson as orjson
from slack_sdk.web import SlackResponse

from sentry.integrations.models.integration import Integration
from sentry.integrations.slack.notifications import send_notification_as_slack
from sentry.integrations.slack.utils.errors import TypedSlackApiError
from sentry.integrations.types import ExternalProviders
from sentry.models.organization import Organization
from sentry.notifications.additional_attachment_manager import slack_attachment_manager
from sentry.testutils.cases import SlackActivityNotificationTest
from sentry.testutils.helpers.notifications import DummyNotification


def additional_attachment_generator_block_kit(
    integration: Integration, organization: Organization
) -> list[dict[str, object]]:
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": organization.slug}},
        {"type": "section", "text": {"type": "mrkdwn", "text": integration.id}},
    ]


class SlackNotificationsTest(SlackActivityNotificationTest):
    def setUp(self) -> None:
        super().setUp()
        self.notification = DummyNotification(self.organization)

    def test_additional_attachment(self) -> None:
        with (
            patch.dict(
                slack_attachment_manager.attachment_generators,
                {ExternalProviders.SLACK: additional_attachment_generator_block_kit},
            ),
        ):
            with self.tasks():
                send_notification_as_slack(self.notification, [self.user], {}, {})

            blocks = orjson.loads(self.mock_post.call_args.kwargs["blocks"])
            text = self.mock_post.call_args.kwargs["text"]

            assert text == "Notification Title"

            assert len(blocks) == 5

            assert blocks[0]["text"]["text"] == "Notification Title"
            assert blocks[1]["text"]["text"] == "*My Title*  \n"
            # Message actions
            assert blocks[2] == {
                "elements": [
                    {
                        "text": {"text": "Go to Zombo.com", "type": "plain_text"},
                        "type": "button",
                        "url": "http://zombo.com",
                        "value": "link_clicked",
                    },
                    {
                        "text": {"text": "Go to Sentry", "type": "plain_text"},
                        "type": "button",
                        "url": "http://sentry.io",
                        "value": "link_clicked",
                    },
                ],
                "type": "actions",
            }
            assert blocks[3]["text"]["text"] == self.organization.slug
            assert blocks[4]["text"]["text"] == self.integration.id

    def test_no_additional_attachment(self) -> None:
        with self.tasks():
            send_notification_as_slack(self.notification, [self.user], {}, {})

        blocks = orjson.loads(self.mock_post.call_args.kwargs["blocks"])
        text = self.mock_post.call_args.kwargs["text"]

        assert text == "Notification Title"
        assert len(blocks) == 3

        assert blocks[0]["text"]["text"] == "Notification Title"
        assert blocks[1]["text"]["text"] == "*My Title*  \n"
        # Message actions
        assert blocks[2] == {
            "elements": [
                {
                    "text": {"text": "Go to Zombo.com", "type": "plain_text"},
                    "type": "button",
                    "url": "http://zombo.com",
                    "value": "link_clicked",
                },
                {
                    "text": {"text": "Go to Sentry", "type": "plain_text"},
                    "type": "button",
                    "url": "http://sentry.io",
                    "value": "link_clicked",
                },
            ],
            "type": "actions",
        }

    def test_send_notification_as_slack(self) -> None:
        with patch.dict(
            slack_attachment_manager.attachment_generators,
            {ExternalProviders.SLACK: additional_attachment_generator_block_kit},
        ):
            with self.tasks():
                send_notification_as_slack(self.notification, [self.user], {}, {})

    def test_send_notification_as_slack_error(self) -> None:
        mock_slack_response = SlackResponse(
            client=None,
            http_verb="POST",
            api_url="https://slack.com/api/chat.postMessage",
            req_args={},
            data={"ok": False},
            headers={},
            status_code=200,
        )

        with (
            patch.dict(
                slack_attachment_manager.attachment_generators,
                {ExternalProviders.SLACK: additional_attachment_generator_block_kit},
            ),
            patch(
                "slack_sdk.web.client.WebClient.chat_postMessage",
                side_effect=TypedSlackApiError("error", mock_slack_response),
            ),
        ):
            with self.tasks():
                send_notification_as_slack(self.notification, [self.user], {}, {})
