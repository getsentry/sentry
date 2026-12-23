import os
from pathlib import Path
from unittest import mock

from sentry.notifications.platform.provider import (
    SendFailure,
    SendFailureStatus,
    SendSuccessResult,
)
from sentry.notifications.platform.push.apns import ApnsDeadToken, ApnsFailure, ApnsSuccess
from sentry.runner.commands.notifications import notifications
from sentry.testutils.cases import CliTestCase
from sentry.testutils.silo import no_silo_test
from sentry.utils import json

NOTIFY_TARGET = "sentry.notifications.platform.service.NotificationService.notify_target"


class NotificationsCliTestCase(CliTestCase):
    command = notifications

    def setUp(self) -> None:
        super().setUp()
        # The test runner has already configured the app and its logging.
        configure_patcher = mock.patch("sentry.runner.commands.notifications._configure")
        configure_patcher.start()
        self.addCleanup(configure_patcher.stop)


@no_silo_test
class NotificationsSendTest(NotificationsCliTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            provider="discord",
            name="Debug Server",
            external_id="1234",
        )
        self.discord_args = [
            "send",
            "discord",
            "-o",
            self.organization.slug,
            "-i",
            "Debug Server",
            "-c",
            "5678",
        ]

    @mock.patch(NOTIFY_TARGET, return_value=SendSuccessResult(provider_message_id="999"))
    def test_send_success(self, mock_notify_target: mock.MagicMock) -> None:
        rv = self.invoke(*self.discord_args)

        assert rv.exit_code == 0, rv.output
        assert mock_notify_target.call_count == 1
        assert rv.output.endswith(
            "'error-alert-service' Discord message sent to channel with ID 5678.\nMessage ID: 999\n"
        )

    @mock.patch(
        NOTIFY_TARGET,
        return_value=SendFailure(
            status=SendFailureStatus.HALT, error_code=403, exception=Exception("Missing Access")
        ),
    )
    def test_send_failure_exits_non_zero(self, mock_notify_target: mock.MagicMock) -> None:
        rv = self.invoke(*self.discord_args)

        assert rv.exit_code == 1
        assert (
            "Failed to send notification (status: halt, error code: 403, error: Missing Access)"
            in rv.output
        )

    def test_unknown_organization_exits_non_zero(self) -> None:
        rv = self.invoke("send", "discord", "-o", "does-not-exist", "-i", "Debug Server")

        assert rv.exit_code == 1
        assert "Organization 'does-not-exist' not found!" in rv.output

    def test_unknown_integration_exits_non_zero(self) -> None:
        rv = self.invoke("send", "discord", "-o", self.organization.slug, "-i", "Nope")

        assert rv.exit_code == 1
        assert "Discord integration 'Nope' not found! Available: 'Debug Server'." in rv.output

    @mock.patch(NOTIFY_TARGET, return_value=SendSuccessResult())
    def test_integration_lookup_is_scoped_to_organization(
        self, mock_notify_target: mock.MagicMock
    ) -> None:
        other_integration = self.create_integration(
            organization=self.create_organization(),
            provider="discord",
            name="Debug Server",
            external_id="4321",
        )

        rv = self.invoke(*self.discord_args)

        assert rv.exit_code == 0, rv.output
        target = mock_notify_target.call_args.kwargs["target"]
        assert target.integration_id == self.integration.id != other_integration.id

    def test_unknown_source_exits_non_zero(self) -> None:
        rv = self.invoke(*self.discord_args, "-s", "not-a-source")

        assert rv.exit_code == 1
        assert "Unknown source 'not-a-source'" in rv.output

    def test_missing_channel_exits_non_zero(self) -> None:
        rv = self.invoke("send", "discord", "-o", self.organization.slug, "-i", "Debug Server")

        assert rv.exit_code == 1
        assert "requires a Discord channel ID. Provide it with `-c`" in rv.output
        assert "`discord.debug-channel`" in rv.output

    def test_slack_requires_organization(self) -> None:
        rv = self.invoke("send", "slack")

        assert rv.exit_code == 2
        assert "Missing option '-o'" in rv.output

    @mock.patch(NOTIFY_TARGET, return_value=SendSuccessResult())
    @mock.patch("sentry.integrations.msteams.utils.find_channel_id", return_value="19:abc@thread")
    def test_send_msteams(
        self, mock_find_channel_id: mock.MagicMock, mock_notify_target: mock.MagicMock
    ) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="msteams", name="Debug Team", external_id="9"
        )

        rv = self.invoke(
            "send", "msteams", "-o", self.organization.slug, "-i", "Debug Team", "-c", "General"
        )

        assert rv.exit_code == 0, rv.output
        assert mock_find_channel_id.call_args.args[1] == "General"
        target = mock_notify_target.call_args.kwargs["target"]
        assert target.provider_key == "msteams"
        assert target.resource_id == "19:abc@thread"
        assert target.integration_id == integration.id

    @mock.patch("sentry.integrations.msteams.utils.find_channel_id", return_value=None)
    def test_send_msteams_unknown_channel(self, mock_find_channel_id: mock.MagicMock) -> None:
        self.create_integration(
            organization=self.organization, provider="msteams", name="Debug Team", external_id="9"
        )

        rv = self.invoke(
            "send", "msteams", "-o", self.organization.slug, "-i", "Debug Team", "-c", "Nope"
        )

        assert rv.exit_code == 1
        assert "Channel 'Nope' not found!" in rv.output

    @mock.patch(NOTIFY_TARGET, autospec=True, return_value=SendSuccessResult())
    def test_send_custom_data(self, mock_notify_target: mock.MagicMock) -> None:
        example = self.invoke("example", "-s", "deploy-release")
        assert example.exit_code == 0, example.output
        data = json.loads(example.output)
        assert "notification_uuid" not in data
        data["version"] = "custom-version"
        with self.runner.isolated_filesystem():
            Path("data.json").write_text(json.dumps(data))

            rv = self.invoke(*self.discord_args, "-s", "deploy-release", "-d", "data.json")

        assert rv.exit_code == 0, rv.output
        service = mock_notify_target.call_args.args[0]
        assert service.data.version == "custom-version"

    def test_send_invalid_data_exits_non_zero(self) -> None:
        with self.runner.isolated_filesystem():
            Path("data.json").write_text(json.dumps({"version": "custom-version"}))

            rv = self.invoke(*self.discord_args, "-s", "deploy-release", "-d", "data.json")

        assert rv.exit_code == 1
        assert "Invalid data in data.json" in rv.output
        assert "organization_id" in rv.output


@no_silo_test
class NotificationsRenderTest(NotificationsCliTestCase):
    def test_render_slack(self) -> None:
        rv = self.invoke("render", "slack", "-s", "deploy-release")

        assert rv.exit_code == 0, rv.output
        payload = json.loads(rv.output)
        assert payload["text"] == "Deployed v1.0.0 of backend, frontend to production"
        assert payload["blocks"][0] == {
            "type": "header",
            "text": {"type": "plain_text", "text": payload["text"]},
        }

    def test_render_email(self) -> None:
        rv = self.invoke("render", "email", "-s", "deploy-release")

        assert rv.exit_code == 0, rv.output
        payload = json.loads(rv.output)
        assert payload["subject"] == "Deployed v1.0.0 of backend, frontend to production"
        assert "Release `v1.0.0` has been deployed" in payload["text"]
        assert "v1.0.0" in payload["html"]

    def test_render_unknown_provider(self) -> None:
        rv = self.invoke("render", "pager", "-s", "deploy-release")

        assert rv.exit_code == 2
        assert "Invalid value for '{email|slack|discord|msteams}'" in rv.output


@no_silo_test
class NotificationsListTest(NotificationsCliTestCase):
    def test_list_registry_json(self) -> None:
        rv = self.invoke("list", "registry", "--json")

        assert rv.exit_code == 0, rv.output
        payload = json.loads(rv.output)
        assert {"key": "slack", "class": "SlackNotificationProvider"} in payload["providers"]
        assert {
            "source": "deploy-release",
            "category": "deploy",
            "class": "DeployReleaseTemplate",
        } in payload["templates"]

    def test_list_integrations_json(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="discord", name="Debug Server", external_id="1"
        )
        self.create_integration(
            organization=self.create_organization(), provider="slack", name="Other", external_id="2"
        )

        rv = self.invoke("list", "integrations", "-o", self.organization.slug, "--json")

        assert rv.exit_code == 0, rv.output
        assert json.loads(rv.output) == [
            {"id": integration.id, "provider": "discord", "name": "Debug Server"}
        ]


@no_silo_test
class NotificationsLoggingTest(NotificationsCliTestCase):
    @mock.patch.dict(os.environ, clear=True)
    def test_hides_info_logs_by_default(self) -> None:
        rv = self.invoke("list", "registry")

        assert rv.exit_code == 0, rv.output
        assert os.environ["SENTRY_LOG_LEVEL"] == "WARNING"

    @mock.patch.dict(os.environ, clear=True)
    def test_verbose_keeps_info_logs(self) -> None:
        rv = self.invoke("-v", "list", "registry")

        assert rv.exit_code == 0, rv.output
        assert "SENTRY_LOG_LEVEL" not in os.environ


@no_silo_test
class NotificationsSendEmailTest(NotificationsCliTestCase):
    @mock.patch("sentry.utils.email.backend.subprocess.check_call")
    def test_preview_opens_mail_client(self, mock_check_call: mock.MagicMock) -> None:
        with self.settings(EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend"):
            rv = self.invoke("send", "email", "--preview", "-s", "deploy-release")

        assert rv.exit_code == 0, rv.output
        assert "'deploy-release' email opened in the local mail client." in rv.output
        assert "Warning" not in rv.output
        (command,) = mock_check_call.call_args.args
        assert command[0] == "open"
        assert command[1].endswith(".eml")

    def test_warns_when_backend_does_not_send(self) -> None:
        with self.settings(EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend"):
            rv = self.invoke("send", "email", "-s", "deploy-release")

        assert rv.exit_code == 0, rv.output
        assert (
            "Warning: the django.core.mail.backends.dummy.EmailBackend mail backend doesn't send email."
            in rv.output
        )


@no_silo_test
class NotificationsSendPushTest(NotificationsCliTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.device = self.create_push_device(token="abc123")
        self.push_args = ["send", "push", "--user-id", self.user.id, "--device-id", self.device.id]
        client_patcher = mock.patch(
            "sentry.notifications.platform.push.apns.get_apns_client", autospec=True
        )
        self.mock_get_client = client_patcher.start()
        self.mock_send = self.mock_get_client.return_value.send
        self.addCleanup(client_patcher.stop)

    def test_success(self) -> None:
        self.mock_send.return_value = ApnsSuccess(apns_id="apns-id-1")

        rv = self.invoke(*self.push_args)

        assert rv.exit_code == 0, rv.output
        assert self.mock_send.call_args.kwargs["device"].token == "abc123"
        assert "apns-id-1" in rv.output
        assert "abc123" not in rv.output

    def test_errors(self) -> None:
        for result, expected in [
            (ApnsFailure(reason="BadDeviceToken", status_code=400), "BadDeviceToken"),
            (ApnsDeadToken(dead_since=self.device.date_updated), "stopped working"),
        ]:
            self.mock_send.return_value = result
            rv = self.invoke(*self.push_args)
            assert rv.exit_code == 1
            assert expected in rv.output
            assert "abc123" not in rv.output

    def test_device_of_another_user(self) -> None:
        rv = self.invoke(
            "send", "push", "--user-id", self.create_user().id, "--device-id", self.device.id
        )

        assert rv.exit_code == 1
        assert "has no device" in rv.output
        assert not self.mock_send.called

    def test_without_credentials(self) -> None:
        self.mock_get_client.return_value = None

        rv = self.invoke(*self.push_args)

        assert rv.exit_code == 1
        assert "SENTRY_APNS_KEY_ID" in rv.output
