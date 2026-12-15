from unittest import mock

import responses
from django.core.exceptions import ValidationError

from sentry.integrations.discord.actions.issue_alert.form import DiscordNotifyServiceForm
from sentry.integrations.discord.actions.issue_alert.notification import DiscordNotifyServiceAction
from sentry.integrations.discord.client import CHANNEL_URL, DISCORD_BASE_URL
from sentry.shared_integrations.exceptions import ApiTimeoutError
from sentry.testutils.cases import RuleTestCase, TestCase
from sentry.testutils.skips import requires_snuba

pytestmark = [requires_snuba]


class DiscordIssueAlertTest(RuleTestCase):
    rule_cls = DiscordNotifyServiceAction

    def setUp(self) -> None:
        self.channel_id = "12345678910"
        self.discord_integration = self.create_integration(
            provider="discord",
            name="Cool server",
            external_id="guild-id",
            organization=self.organization,
        )
        self.tags = "environment, user"
        self.rule = self.get_rule(
            data={
                "server": self.discord_integration.id,
                "channel_id": self.channel_id,
                "tags": self.tags,
            }
        )

    def test_label(self) -> None:
        label = self.rule.render_label()
        assert (
            label
            == f"Send a notification to the Cool server Discord server in the channel with ID or URL: {self.channel_id} and show tags [{self.tags}] in the notification."
        )


class DiscordNotifyServiceFormTest(TestCase):
    def setUp(self) -> None:
        self.guild_id = "guild-id"
        self.channel_id = "12345678910"
        self.discord_integration = self.create_integration(
            provider="discord",
            name="Cool server",
            external_id=self.guild_id,
            organization=self.organization,
        )
        self.other_integration = self.create_integration(
            provider="discord",
            name="Uncool server",
            external_id="different-guild-id",
            organization=self.organization,
        )
        self.integrations = [self.discord_integration, self.other_integration]

        self.form = DiscordNotifyServiceForm(
            data={
                "server": self.discord_integration.id,
                "channel_id": self.channel_id,
            },
            integrations=self.integrations,
        )

    def test_has_choices(self) -> None:
        form = DiscordNotifyServiceForm(integrations=self.integrations)
        assert form.fields["server"].choices == [  # type: ignore[attr-defined]
            (self.discord_integration.id, self.discord_integration.name),
            (self.other_integration.id, self.other_integration.name),
        ]

    @mock.patch(
        "sentry.integrations.discord.actions.issue_alert.form.validate_channel_id",
        return_value=None,
    )
    def test_valid(self, mock_validate_channel_id: mock.MagicMock) -> None:
        self.form.full_clean()
        assert self.form.is_valid()
        assert mock_validate_channel_id.call_count == 1

    @responses.activate
    @mock.patch(
        "sentry.integrations.discord.actions.issue_alert.form.get_channel_id_from_url",
        return_value="",
    )
    def test_no_channel_id(self, mock_get_channel_id_from_url: mock.MagicMock) -> None:
        responses.add(
            responses.GET,
            f"{DISCORD_BASE_URL}{CHANNEL_URL.format(channel_id='')}",
            status=400,
        )
        self.form.full_clean()
        assert not self.form.is_valid()
        assert mock_get_channel_id_from_url.call_count == 1
        assert len(responses.calls) == 1

    def test_no_server(self) -> None:
        form = DiscordNotifyServiceForm(integrations=self.integrations)
        form.full_clean()
        assert not form.is_valid()

    @mock.patch(
        "sentry.integrations.discord.actions.issue_alert.form.validate_channel_id",
        return_value=None,
    )
    def test_no_tags(self, mock_validate_channel_id: mock.MagicMock) -> None:
        self.form.full_clean()
        assert self.form.is_valid()
        assert mock_validate_channel_id.call_count == 1

    @mock.patch(
        "sentry.integrations.discord.actions.issue_alert.form.validate_channel_id",
        side_effect=ValidationError("bad"),
    )
    def test_invalid_channel_id(self, mock_validate_channel_id: mock.MagicMock) -> None:
        self.form.full_clean()
        assert not self.form.is_valid()
        assert mock_validate_channel_id.call_count == 1

    @mock.patch(
        "sentry.integrations.discord.actions.issue_alert.form.validate_channel_id",
        side_effect=ApiTimeoutError("Discord channel lookup timed out"),
    )
    def test_channel_id_lookup_timeout(self, mock_validate_channel_id: mock.MagicMock) -> None:
        form = DiscordNotifyServiceForm(
            data={
                "server": self.discord_integration.id,
                "channel_id": self.channel_id,
                "tags": "environment",
            },
            integrations=self.integrations,
        )

        form.full_clean()
        assert not form.is_valid()
        assert mock_validate_channel_id.call_count == 1

    def test_get_channel_id_bad(self) -> None:
        form = DiscordNotifyServiceForm(
            data={
                "server": self.discord_integration.id,
                "channel_id": "https://discord.com/channels/server/",
                "tags": "environment",
            },
            integrations=self.integrations,
        )

        form.full_clean()
        assert not form.is_valid()

    @mock.patch(
        "sentry.integrations.discord.actions.issue_alert.form.validate_channel_id",
        return_value=None,
    )
    def test_get_channel_id_updates(self, mock_validate_channel_id: mock.MagicMock) -> None:
        form = DiscordNotifyServiceForm(
            data={
                "server": self.discord_integration.id,
                "channel_id": "https://discord.com/channels/server/12345678910",
                "tags": "environment",
            },
            integrations=self.integrations,
        )
        form.full_clean()
        assert form.is_valid()
        assert form.cleaned_data["channel_id"] == "12345678910"
        assert mock_validate_channel_id.call_count == 1
