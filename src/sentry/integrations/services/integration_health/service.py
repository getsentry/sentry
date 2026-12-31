from abc import abstractmethod

from sentry.hybridcloud.rpc.resolvers import ByOrganizationId
from sentry.hybridcloud.rpc.service import RpcService, cell_rpc_method
from sentry.silo.base import SiloMode


class IntegrationHealthService(RpcService):
    key = "integration_health"
    local_mode = SiloMode.CELL

    @classmethod
    def get_local_implementation(cls) -> RpcService:
        from sentry.integrations.services.integration_health.impl import (
            DatabaseBackedIntegrationHealthService,
        )

        return DatabaseBackedIntegrationHealthService()

    @cell_rpc_method(resolve=ByOrganizationId())
    @abstractmethod
    def record_access(
        self, *, organization_id: int, integration_id: int, reason: str | None
    ) -> None:
        """
        Record that Sentry could reach and log in to an organization's integration, or why it
        couldn't. Pass `reason=None` after a success.
        """


integration_health_service = IntegrationHealthService.create_delegation()
