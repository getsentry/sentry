from sentry.integrations.services.organization_integration.service import (
    OrganizationIntegrationService,
)
from sentry.integrations.slack.default_channel import clear_default_channels


class DatabaseBackedOrganizationIntegrationService(OrganizationIntegrationService):
    def clear_integration_references(self, *, organization_id: int, integration_id: int) -> None:
        clear_default_channels(organization_id=organization_id, integration_id=integration_id)
