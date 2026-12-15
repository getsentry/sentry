from sentry.seer.agent.agent_access_rules import (
    AgentAccessRules,
    AssistedQueryAccessRules,
    ChatAccessRules,
)

AGENT_ACCESS_RULES: dict[str, type[AgentAccessRules]] = {}


def register_agent(name: str, access_rules: type[AgentAccessRules] = AgentAccessRules) -> None:
    if name in AGENT_ACCESS_RULES:
        raise ValueError(f"Agent {name!r} is already registered")
    AGENT_ACCESS_RULES[name] = access_rules


register_agent("chat", ChatAccessRules)
register_agent("assisted_query", AssistedQueryAccessRules)
