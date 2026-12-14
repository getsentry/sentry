from __future__ import annotations

from tools.api_guidelines.api_enforcement_tool import TOOLS
from tools.api_guidelines.rules import RULES


def test_every_rule_a_tool_posts_has_a_title() -> None:
    missing: list[str] = []
    for tool in TOOLS:
        for rule in tool.rules:
            if not RULES[rule].title:
                missing.append(f"{tool.name} {rule}")
    assert not missing, (
        f"{sorted(missing)} have no title. Add a title, fix and docs link to their RuleConfig in "
        "tools/api_guidelines/rules.py, since the PR comment shows them as the heading of the rows"
    )
