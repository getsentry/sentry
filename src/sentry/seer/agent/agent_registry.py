from sentry.seer.agent.conversation_permissions import (
    AssistedQueryPermission,
    BaseAgentPermission,
    ChatPermission,
)

AGENT_PERMISSIONS: dict[str, type[BaseAgentPermission]] = {}


def register_agent(name: str, permission: type[BaseAgentPermission] = BaseAgentPermission) -> None:
    if name in AGENT_PERMISSIONS:
        raise ValueError(f"Agent {name!r} is already registered")
    AGENT_PERMISSIONS[name] = permission


register_agent("chat", ChatPermission)
register_agent("assisted_query", AssistedQueryPermission)
