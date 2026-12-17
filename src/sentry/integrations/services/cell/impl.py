from sentry.integrations.services.cell.service import IntegrationCellService
from sentry.integrations.slack.default_channel import clear_default_channels


class DatabaseBackedIntegrationCellService(IntegrationCellService):
    def clear_integration_references(self, *, organization_id: int, integration_id: int) -> None:
        clear_default_channels(organization_id=organization_id, integration_id=integration_id)
