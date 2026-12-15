from __future__ import annotations

from tools.api_guidelines.api_enforcement_registry import API_ENFORCEMENT_TOOLS
from tools.api_guidelines.rules import RULES, ApiRule


def test_every_rule_a_tool_posts_has_a_title() -> None:
    missing: list[str] = []
    for tool in API_ENFORCEMENT_TOOLS:
        for rule in tool.rules:
            if not RULES[rule].title:
                missing.append(f"{tool.name} {rule}")
    assert not missing, (
        f"{sorted(missing)} have no title. Add a title, fix and docs link to their RuleConfig in "
        "tools/api_guidelines/rules.py, since the PR comment shows them as the heading of the rows"
    )


def test_no_rule_belongs_to_two_tools() -> None:
    owners: dict[ApiRule, str] = {}
    shared: list[str] = []
    for tool in API_ENFORCEMENT_TOOLS:
        for rule in tool.rules:
            if rule in owners:
                shared.append(f"{rule} ({owners[rule]}, {tool.name})")
            owners[rule] = tool.name
    assert not shared, (
        f"{sorted(shared)} are posted by two tools. Each rule's findings come from one tool, "
        "so its rows land in one section of the PR comment"
    )
