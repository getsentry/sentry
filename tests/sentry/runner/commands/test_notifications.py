from unittest import mock

from sentry.notifications.platform.provider import (
    SendFailure,
    SendFailureStatus,
    SendSuccessResult,
)
from sentry.runner.commands.notifications import notifications
from sentry.testutils.cases import CliTestCase
from sentry.testutils.silo import no_silo_test

NOTIFY_TARGET = "sentry.notifications.platform.service.NotificationService.notify_target"


@no_silo_test
class NotificationsSendTest(CliTestCase):
    command = notifications

    def setUp(self) -> None:
        super().setUp()
        # The test runner has already configured the app.
        configure_patcher = mock.patch("sentry.runner.configure")
        configure_patcher.start()
        self.addCleanup(configure_patcher.stop)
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

    @mock.patch(NOTIFY_TARGET, return_value=SendSuccessResult())
    def test_send_success(self, mock_notify_target: mock.MagicMock) -> None:
        rv = self.invoke(*self.discord_args)

        assert rv.exit_code == 0, rv.output
        assert mock_notify_target.call_count == 1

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
        assert "Discord integration 'Nope' not found!" in rv.output

    def test_msteams_exits_non_zero(self) -> None:
        rv = self.invoke("send", "msteams")

        assert rv.exit_code == 1
        assert "Not implemented yet!" in rv.output
