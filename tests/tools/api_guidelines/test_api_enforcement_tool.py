from __future__ import annotations

import pytest

from tools.api_guidelines.api_enforcement_registry import API_ENFORCEMENT_TOOLS
from tools.api_guidelines.api_enforcement_tool import ApiEnforcementTool
from tools.api_guidelines.findings import ApiEnforcementFinding, ApiEnforcementToolName
from tools.api_guidelines.rules import BASELINED_RULES, RULES, ApiRule
from tools.flake8_plugin import PublishStatus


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


def test_every_tool_with_a_baselined_rule_has_repo_findings() -> None:
    missing: list[str] = []
    for tool in API_ENFORCEMENT_TOOLS:
        baselined = tool.rules & BASELINED_RULES
        if baselined and tool.repo_findings is ApiEnforcementTool.repo_findings:
            missing.append(f"{tool.__name__} ({', '.join(sorted(baselined))})")
    assert not missing, (
        f"{missing} own rules with baselined=True but don't override repo_findings(). Add it, "
        "so exceptions.json records their findings"
    )


def test_every_baselined_rule_has_a_tool() -> None:
    baselined: set[ApiRule] = set()
    for tool in API_ENFORCEMENT_TOOLS:
        baselined |= tool.rules & BASELINED_RULES
    missing: list[str] = []
    for rule in sorted(BASELINED_RULES - baselined):
        missing.append(str(rule))
    assert not missing, (
        f"{missing} have baselined=True but no tool in API_ENFORCEMENT_TOOLS owns them, so nothing "
        "records their findings in exceptions.json"
    )


class _NamedFindingsTool(ApiEnforcementTool):
    name = ApiEnforcementToolName.SCHEMA_DIFF
    rules = frozenset({ApiRule.S039})

    def pr_findings(self) -> list[ApiEnforcementFinding]:
        return []

    def _format_finding(self, finding: ApiEnforcementFinding) -> str:
        return f"finding {finding.key}"


def _finding(key: str) -> ApiEnforcementFinding:
    return ApiEnforcementFinding(
        rule=ApiRule.S039,
        path="tests/apidocs/openapi-derefed.json",
        line=None,
        scope="GET /api/0/organizations/{org}/",
        key=key,
        publish_status=PublishStatus.PUBLIC,
    )


def test_print_findings_prints_each_one_the_way_the_tool_formats_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _NamedFindingsTool().print_findings([_finding("200:role"), _finding("200:name")])

    assert capsys.readouterr().out.splitlines() == ["finding 200:role", "finding 200:name"]
