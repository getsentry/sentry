from sentry.integrations.services.cell.service import IntegrationCellService
from sentry.integrations.services.repository import repository_service
from sentry.integrations.slack.default_channel import clear_default_channels


class DatabaseBackedIntegrationCellService(IntegrationCellService):
    def clear_integration_references(
        self, *, organization_id: int, integration_id: int, organization_integration_id: int
    ) -> None:
        repository_service.disassociate_organization_integration(
            organization_id=organization_id,
            organization_integration_id=organization_integration_id,
            integration_id=integration_id,
        )
        clear_default_channels(organization_id=organization_id, integration_id=integration_id)
