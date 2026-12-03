from abc import abstractmethod

from sentry.hybridcloud.rpc.resolvers import ByOrganizationId
from sentry.hybridcloud.rpc.service import RpcService, cell_rpc_method
from sentry.silo.base import SiloMode


class AwsSeerService(RpcService):
    key = "aws_seer"
    local_mode = SiloMode.CELL

    @classmethod
    def get_local_implementation(cls) -> RpcService:
        from sentry.integrations.services.aws_seer.impl import CellAwsSeerService

        return CellAwsSeerService()

    @cell_rpc_method(resolve=ByOrganizationId())
    @abstractmethod
    def get_principal_arn(self, *, organization_id: int) -> str | None:
        """Return the principal ARN stored in the cell's environment."""

    @cell_rpc_method(resolve=ByOrganizationId())
    @abstractmethod
    def get_or_create_external_id(self, *, organization_id: int) -> str:
        """Return the organization's durable AWS trust identifier, allocating it if needed."""


aws_seer_service = AwsSeerService.create_delegation()
