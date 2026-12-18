from __future__ import annotations

from sentry.integrations import integration_health
from sentry.integrations.services.integration_health.service import IntegrationHealthService


class DatabaseBackedIntegrationHealthService(IntegrationHealthService):
    def record_access(
        self, *, organization_id: int, integration_id: int, reason: str | None
    ) -> None:
        integration_health.record_access(
            organization_id=organization_id, integration_id=integration_id, reason=reason
        )
