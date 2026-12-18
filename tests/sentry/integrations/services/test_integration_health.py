from sentry.integrations.models.integration_health import IntegrationHealth
from sentry.integrations.services.integration_health import integration_health_service
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode


@all_silo_test
class IntegrationHealthServiceTest(TestCase):
    def test_record_access_writes_to_the_cell(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="github", external_id="1"
        )

        integration_health_service.record_access(
            organization_id=self.organization.id,
            integration_id=integration.id,
            reason="installation_suspended",
        )

        with assume_test_silo_mode(SiloMode.CELL):
            health = IntegrationHealth.objects.get(
                organization_id=self.organization.id, integration_id=integration.id
            )
        assert health.reason == "installation_suspended"
