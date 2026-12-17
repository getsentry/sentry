from sentry.integrations.services.cell_integration.service import CellIntegrationService
from sentry.integrations.slack.default_channel import clear_default_channels


class DatabaseBackedCellIntegrationService(CellIntegrationService):
    def clear_integration_references(self, *, organization_id: int, integration_id: int) -> None:
        clear_default_channels(organization_id=organization_id, integration_id=integration_id)
