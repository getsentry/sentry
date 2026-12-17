from abc import abstractmethod

from sentry.hybridcloud.rpc.resolvers import ByOrganizationId
from sentry.hybridcloud.rpc.service import RpcService, cell_rpc_method
from sentry.silo.base import SiloMode


class OrganizationIntegrationService(RpcService):
    key = "organization_integration"
    local_mode = SiloMode.CELL

    @classmethod
    def get_local_implementation(cls) -> RpcService:
        from sentry.integrations.services.organization_integration.impl import (
            DatabaseBackedOrganizationIntegrationService,
        )

        return DatabaseBackedOrganizationIntegrationService()

    @cell_rpc_method(resolve=ByOrganizationId(), return_none_if_mapping_not_found=True)
    @abstractmethod
    def clear_integration_references(self, *, organization_id: int, integration_id: int) -> None:
        """
        Removes the cell's references to an integration the organization uninstalled. Called for
        every delivery of the deletion outbox, so it must be idempotent.
        """


organization_integration_service = OrganizationIntegrationService.create_delegation()
