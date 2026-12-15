from rest_framework.exceptions import NotFound
from rest_framework.request import Request

from sentry import features
from sentry.models.organization import Organization
from sentry.seer.agent.conversation_permissions import (
    AssistedQueryPermission,
    BaseAgentPermission,
    ChatPermission,
)

_AGENT_PERMISSIONS: dict[str, type[BaseAgentPermission]] = {}


def register_agent(name: str, permission: type[BaseAgentPermission] = BaseAgentPermission) -> None:
    if name in _AGENT_PERMISSIONS:
        raise ValueError(f"Agent {name!r} is already registered")
    _AGENT_PERMISSIONS[name] = permission


register_agent("chat", ChatPermission)
register_agent("assisted_query", AssistedQueryPermission)


def authorize_agent(
    request: Request, organization: Organization, agent: str
) -> BaseAgentPermission:
    """Only explicitly registered agents are available through the Sentry proxy."""
    permission_class = _AGENT_PERMISSIONS.get(agent)
    if permission_class is None or not features.has(
        "organizations:enable-harness-v2", organization, actor=request.user
    ):
        raise NotFound
    permission = permission_class(request, organization)
    permission.check_access()
    return permission
