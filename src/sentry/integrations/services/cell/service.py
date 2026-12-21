from abc import abstractmethod

from sentry.hybridcloud.rpc.resolvers import ByOrganizationId
from sentry.hybridcloud.rpc.service import RpcService, cell_rpc_method
from sentry.silo.base import SiloMode


class IntegrationCellService(RpcService):
    key = "integration_cell"
    local_mode = SiloMode.CELL

    @classmethod
    def get_local_implementation(cls) -> RpcService:
        from sentry.integrations.services.cell.impl import (
            DatabaseBackedIntegrationCellService,
        )

        return DatabaseBackedIntegrationCellService()

    @cell_rpc_method(resolve=ByOrganizationId(), return_none_if_mapping_not_found=True)
    @abstractmethod
    def clear_integration_references(
        self, *, organization_id: int, integration_id: int, organization_integration_id: int
    ) -> None:
        """
        Removes the cell's references to an integration after an organization has uninstalled:
        repository links, code mappings and code owners, Seer settings, and default Slack
        channels.
        """


integration_cell_service = IntegrationCellService.create_delegation()
