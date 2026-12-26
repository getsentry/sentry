from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from rest_framework.serializers import BaseSerializer

from sentry.organizations.services.organization.model import RpcUserOrganizationContext
from sentry.users.models.user import User


class InvalidHandoffContext(ValueError):
    pass


Context = TypeVar("Context")


class Flow(ABC, Generic[Context]):
    def get_context_serializer(self) -> type[BaseSerializer[Context]] | None:
        return None

    @abstractmethod
    def render(
        self, context: object, *, user: User, organization_context: RpcUserOrganizationContext
    ) -> str:
        pass
