from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, _patch, patch

import responses
from slack_sdk.web.slack_response import SlackResponse

from sentry.integrations.slack import SlackNotifyServiceAction
from sentry.integrations.slack.actions.form import SlackNotifyServiceForm
from sentry.integrations.slack.utils.constants import SLACK_RATE_LIMITED_MESSAGE
from sentry.integrations.slack.utils.errors import TypedSlackApiError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import RuleTestCase
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba
from tests.sentry.integrations.slack.utils.test_mock_slack_response import mock_slack_response

pytestmark = [requires_snuba]


class SlackNotifyActionTest(RuleTestCase):
    rule_cls = SlackNotifyServiceAction

    def get_slack_notify_rule(self, **kwargs: Any) -> SlackNotifyServiceAction:
        rule = self.get_rule(**kwargs)
        assert isinstance(rule, SlackNotifyServiceAction)
        return rule

    def mock_list(
        self, list_type: str, channels: object, result_name: str = "channels"
    ) -> _patch[MagicMock]:
        return mock_slack_response(f"{list_type}_list", body={"ok": True, result_name: channels})

    def mock_conversations_info(self, channel: object) -> _patch[MagicMock]:
        return mock_slack_response(
            "conversations_info",
            body={"ok": True, "channel": channel},
            req_args={"channel": channel},
        )

    def mock_msg_schedule_response(
        self, channel_id: str, result_name: str = "channel"
    ) -> _patch[MagicMock]:
        if channel_id == "channel_not_found":
            body = {"ok": False, "error": "channel_not_found"}
        else:
            body = {
                "ok": True,
                result_name: channel_id,
                "scheduled_message_id": "Q1298393284",
            }
        return mock_slack_response("chat_scheduleMessage", body)

    def mock_msg_delete_scheduled_response(
        self, channel_id: str, result_name: str = "channel"
    ) -> _patch[MagicMock]:
        return mock_slack_response("chat_deleteScheduledMessage", {"ok": True})

    def setUp(self) -> None:
        self.organization = self.get_event().project.organization
        self.integration, self.org_integration = self.create_provider_integration_for(
            organization=self.organization,
            user=self.user,
            external_id="TXXXXXXX1",
            metadata={
                "access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "domain_name": "sentry.slack.com",
                "installation_type": "born_as_bot",
            },
            name="Awesome Team",
            provider="slack",
        )

    def assert_form_valid(
        self,
        form: SlackNotifyServiceForm,
        expected_channel_id: str,
        expected_channel: str,
    ) -> None:
        assert form.is_valid()
        assert form.cleaned_data["channel_id"] == expected_channel_id
        assert form.cleaned_data["channel"] == expected_channel

    def test_render_label_with_notes(self) -> None:
        rule = self.get_slack_notify_rule(
            data={
                "workspace": self.integration.id,
                "channel": "#my-channel",
                "channel_id": "",
                "tags": "one, two",
                "notes": "fix this @colleen",
            }
        )

        assert (
            rule.render_label()
            == 'Send a notification to the Awesome Team Slack workspace to #my-channel and show tags [one, two] and notes "fix this @colleen" in notification'
        )

    def test_render_label_without_integration(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.delete()

        rule = self.get_slack_notify_rule(
            data={
                "workspace": self.integration.id,
                "channel": "#my-channel",
                "channel_id": "",
                "tags": "",
            }
        )

        label = rule.render_label()
        assert label == "Send a notification to the [removed] Slack workspace to #my-channel"

    @responses.activate
    def test_valid_bot_channel_selected(self) -> None:
        integration, _ = self.create_provider_integration_for(
            organization=self.event.project.organization,
            user=self.user,
            provider="slack",
            name="Awesome Team",
            external_id="TXXXXXXX2",
            metadata={
                "access_token": "xoxp-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "domain_name": "sentry.slack.com",
                "installation_type": "born_as_bot",
            },
        )
        rule = self.get_slack_notify_rule(
            data={"workspace": integration.id, "channel": "#my-channel", "tags": ""}
        )

        with self.mock_msg_schedule_response("chan-id"):
            with self.mock_msg_delete_scheduled_response("chan-id"):
                form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
                assert form.is_valid()
                self.assert_form_valid(form, "chan-id", "#my-channel")

    @responses.activate
    def test_valid_member_selected(self) -> None:
        rule = self.get_slack_notify_rule(
            data={"workspace": self.integration.id, "channel": "@morty", "tags": ""}
        )

        members = {
            "ok": "true",
            "members": [
                {"name": "morty", "id": "morty-id"},
                {"name": "other-user", "id": "user-id"},
            ],
        }

        with self.mock_msg_schedule_response("channel_not_found"):
            with self.mock_list("users", members["members"], "members"):
                form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
                assert form.is_valid()
                self.assert_form_valid(form, "morty-id", "@morty")

    def test_invalid_channel_selected(self) -> None:
        rule = self.get_slack_notify_rule(
            data={"workspace": self.integration.id, "channel": "#my-channel", "tags": ""}
        )

        members = [{"name": "other-member", "id": "member-id"}]

        with self.mock_msg_schedule_response("channel_not_found"):
            with self.mock_list("users", members, "members"):
                form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())

                assert not form.is_valid()
                assert len(form.errors) == 1

    @responses.activate
    @patch("slack_sdk.web.client.WebClient.users_list")
    def test_rate_limited_response(self, mock_api_call: MagicMock) -> None:
        """Should surface a 429 from Slack to the frontend form"""

        mock_api_call.side_effect = TypedSlackApiError(
            message="ratelimited",
            response=SlackResponse(
                client=None,
                http_verb="POST",
                api_url="https://slack.com/api/users.list",
                req_args={},
                data={"ok": False, "error": "rate_limited"},
                headers={},
                status_code=429,
            ),
        )

        with self.mock_msg_schedule_response("channel_not_found"):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "channel": "#my-channel",
                    "input_channel_id": "",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert not form.is_valid()
            assert SLACK_RATE_LIMITED_MESSAGE in str(form.errors.values())

    def test_channel_id_provided_sdk(self) -> None:
        channel = {"name": "my-channel", "id": "C2349874"}
        with self.mock_conversations_info(channel):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "channel": "#my-channel",
                    "input_channel_id": "C2349874",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert form.is_valid()

    def test_only_channel_id_provided_sdk(self) -> None:
        channel = {"name": "my-channel", "id": "C2349874"}
        with self.mock_conversations_info(channel):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "input_channel_id": "C2349874",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert form.is_valid()
            assert form.cleaned_data["channel"] == "my-channel"
            assert form.cleaned_data["channel_id"] == "C2349874"

    def test_only_user_id_provided_sdk(self) -> None:
        with mock_slack_response(
            "users_info",
            body={"ok": True, "user": {"id": "U2349874", "name": "morty"}},
        ):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "input_channel_id": "U2349874",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert form.is_valid()
            assert form.cleaned_data["channel"] == "morty"
            assert form.cleaned_data["channel_id"] == "U2349874"

    def test_only_invalid_channel_id_provided_sdk(self) -> None:
        with patch(
            "slack_sdk.web.client.WebClient.conversations_info",
            side_effect=TypedSlackApiError(
                "", response={"ok": False, "error": "channel_not_found"}
            ),
        ):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "input_channel_id": "C1234567",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert not form.is_valid()
            assert "Channel not found. Invalid ID provided." in str(form.errors.values())

    def test_no_channel_name_or_id_provided(self) -> None:
        rule = self.get_slack_notify_rule(data={"workspace": self.integration.id, "tags": ""})

        form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
        assert not form.is_valid()
        assert ["Slack: Channel name or channel ID is required."] in form.errors.values()

    def test_blank_channel_name_and_no_id_provided(self) -> None:
        rule = self.get_slack_notify_rule(
            data={"workspace": self.integration.id, "channel": "   ", "tags": ""}
        )

        form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
        assert not form.is_valid()
        assert ["Slack: Channel name or channel ID is required."] in form.errors.values()

    def test_only_user_id_provided_display_name_fallback_sdk(self) -> None:
        with mock_slack_response(
            "users_info",
            body={"ok": True, "user": {"id": "U2349874", "profile": {"display_name": "Morty"}}},
        ):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "input_channel_id": "U2349874",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert form.is_valid()
            assert form.cleaned_data["channel"] == "Morty"

    def test_invalid_channel_id_provided_sdk(self) -> None:
        with patch(
            "slack_sdk.web.client.WebClient.conversations_info",
            side_effect=TypedSlackApiError(
                "", response={"ok": False, "error": "channel_not_found"}
            ),
        ):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "channel": "#my-chanel",
                    "input_channel_id": "C1234567",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert not form.is_valid()
            assert "Channel not found. Invalid ID provided." in str(form.errors.values())

    def test_invalid_channel_name_provided_sdk(self) -> None:
        channel = {"name": "my-channel", "id": "C2349874"}
        with self.mock_conversations_info(channel):
            rule = self.get_slack_notify_rule(
                data={
                    "workspace": self.integration.id,
                    "channel": "#my-chanel",
                    "input_channel_id": "C1234567",
                    "tags": "",
                }
            )

            form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
            assert not form.is_valid()
            assert "Slack: Slack channel name from ID does not match input channel name." in str(
                form.errors.values()
            )

    def test_invalid_workspace(self) -> None:
        # the workspace _should_ be the integration id

        rule = self.get_slack_notify_rule(
            data={"workspace": "unknown", "channel": "#my-channel", "tags": ""}
        )

        form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
        assert not form.is_valid()
        assert ["Slack: Workspace is a required field."] in form.errors.values()

    @responses.activate
    def test_display_name_conflict(self) -> None:
        rule = self.get_slack_notify_rule(
            data={"workspace": self.integration.id, "channel": "@morty", "tags": ""}
        )

        members = {
            "ok": "true",
            "members": [
                {"name": "first-morty", "id": "morty-id", "profile": {"display_name": "morty"}},
                {"name": "second-morty", "id": "user-id", "profile": {"display_name": "morty"}},
            ],
        }

        with self.mock_msg_schedule_response("channel_not_found"):
            with self.mock_list("users", members["members"], "members"):
                form = SlackNotifyServiceForm(rule.data, integrations=rule.get_integrations())
                assert not form.is_valid()
                assert [
                    "Slack: Multiple users were found with display name '@morty'. Please use your username, found at sentry.slack.com/account/settings#username."
                ] in form.errors.values()
