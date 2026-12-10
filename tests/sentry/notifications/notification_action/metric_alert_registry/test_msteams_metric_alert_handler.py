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


class TestMsteamsMetricAlertHandler(MetricAlertHandlerBase):
    def setUp(self) -> None:
        self.create_models()
        self.integration = self.create_integration(
            organization=self.organization,
            provider=IntegrationProviderSlug.MSTEAMS,
            external_id="team-123",
            metadata={"service_url": "https://smba.trafficmanager.net/amer/"},
        )
        self.action = self.create_action(
            type=Action.Type.MSTEAMS,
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

    @mock.patch("sentry.integrations.msteams.integration.MsTeamsClient")
    def test_sends_through_notification_platform(self, mock_client: mock.MagicMock) -> None:
        metric_alert_handler_registry.get(Action.Type.MSTEAMS).invoke_legacy_registry(
            self.invocation()
        )

        mock_client.return_value.send_card.assert_called_once()
        assert mock_client.return_value.send_card.call_args.kwargs["conversation_id"] == (
            "channel123"
        )

    @mock.patch("sentry.integrations.msteams.integration.MsTeamsClient")
    def test_skips_disabled_org_integration(self, mock_client: mock.MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                integration_id=self.integration.id, organization_id=self.organization.id
            ).update(status=ObjectStatus.DISABLED)

        metric_alert_handler_registry.get(Action.Type.MSTEAMS).invoke_legacy_registry(
            self.invocation()
        )

        mock_client.return_value.send_card.assert_not_called()
