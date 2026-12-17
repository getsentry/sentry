from abc import abstractmethod

from sentry.hybridcloud.rpc.resolvers import ByOrganizationId
from sentry.hybridcloud.rpc.service import RpcService, cell_rpc_method
from sentry.silo.base import SiloMode


class CellIntegrationService(RpcService):
    key = "cell_integration"
    local_mode = SiloMode.CELL

    @classmethod
    def get_local_implementation(cls) -> RpcService:
        from sentry.integrations.services.cell_integration.impl import (
            DatabaseBackedCellIntegrationService,
        )

        return DatabaseBackedCellIntegrationService()

    @cell_rpc_method(resolve=ByOrganizationId(), return_none_if_mapping_not_found=True)
    @abstractmethod
    def clear_integration_references(self, *, organization_id: int, integration_id: int) -> None:
        """
        Removes the cell's references to an integration the organization uninstalled. Called for
        every delivery of the deletion outbox, so it must be idempotent.
        """


cell_integration_service = CellIntegrationService.create_delegation()
