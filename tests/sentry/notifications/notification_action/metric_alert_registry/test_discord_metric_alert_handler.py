import uuid
from unittest import mock

from sentry.constants import ObjectStatus
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.notifications.models.notificationaction import ActionTarget
from sentry.notifications.notification_action.registry import metric_alert_handler_registry
from sentry.silo.base import SiloMode
from sentry.testutils.silo import assume_test_silo_mode
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.types import ActionInvocation
from tests.sentry.notifications.notification_action.test_metric_alert_registry_handlers import (
    MetricAlertHandlerBase,
)


class TestDiscordMetricAlertHandler(MetricAlertHandlerBase):
    def setUp(self) -> None:
        self.create_models()
        self.integration = self.create_integration(
            organization=self.organization,
            provider=IntegrationProviderSlug.DISCORD,
            external_id="guild-123",
        )
        self.action = self.create_action(
            type=Action.Type.DISCORD,
            integration_id=self.integration.id,
            config={
                "target_identifier": "channel123",
                "target_display": "Channel 123",
                "target_type": ActionTarget.SPECIFIC,
            },
        )

    def invocation(self) -> ActionInvocation:
        return ActionInvocation(
            event_data=self.event_data,
            action=self.action,
            detector=self.detector,
            notification_uuid=str(uuid.uuid4()),
            workflow_id=self.workflow.id,
        )

    @mock.patch("sentry.integrations.discord.integration.DiscordClient")
    def test_sends_through_notification_platform(self, mock_client: mock.MagicMock) -> None:
        metric_alert_handler_registry.get(Action.Type.DISCORD).invoke_legacy_registry(
            self.invocation()
        )

        send_message = mock_client.return_value.send_message
        send_message.assert_called_once()
        assert send_message.call_args.kwargs["channel_id"] == "channel123"

    @mock.patch("sentry.integrations.discord.integration.DiscordClient")
    def test_skips_disabled_org_integration(self, mock_client: mock.MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                integration_id=self.integration.id, organization_id=self.organization.id
            ).update(status=ObjectStatus.DISABLED)

        metric_alert_handler_registry.get(Action.Type.DISCORD).invoke_legacy_registry(
            self.invocation()
        )

        mock_client.return_value.send_message.assert_not_called()
