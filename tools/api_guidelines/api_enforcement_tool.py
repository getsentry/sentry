from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from tools.api_guidelines.baseline import ApiEnforcementRepoFindings
from tools.api_guidelines.findings import ApiEnforcementFinding, ApiEnforcementToolName
from tools.api_guidelines.rules import ApiRule


def escape_workflow_data(value: str) -> str:
    """A workflow command's message, escaped the way GitHub expects"""
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def escape_workflow_property(value: str) -> str:
    """A workflow command's property (i.e file or title), escaped the way GitHub expects"""
    return escape_workflow_data(value).replace(":", "%3A").replace(",", "%2C")


class ApiEnforcementTool(ABC):
    """The base class every checker whose findings the PR comment posts inherits from. Each tool
    takes its inputs in its constructor, since what it can read depends on the job it runs in. A
    tool with baselined rules also records them in exceptions.json through repo_findings
    `name` the comment section it fills
    `rules` the rules its rows can have
    """

    name: ClassVar[ApiEnforcementToolName]
    rules: ClassVar[frozenset[ApiRule]]

    @abstractmethod
    def pr_findings(self) -> list[ApiEnforcementFinding]:
        """Returns the findings the PR adds"""

    def repo_findings(self) -> ApiEnforcementRepoFindings:
        """Returns its findings for exceptions.json, and what it looked at to find them. Only a tool
        with baselined rules overrides it, which the registry tests check
        """
        raise NotImplementedError(f"{type(self).__name__} has no baselined rules to record")

    def print_findings(self, findings: list[ApiEnforcementFinding]) -> None:
        """Prints each finding to the job log, one line each
        `findings` the findings pr_findings returned
        """
        for finding in findings:
            print(self._format_finding(finding))

    def _format_finding(self, finding: ApiEnforcementFinding) -> str:
        """One finding as a line for the job log. A tool overrides it to show its findings
        somewhere else, i.e flake8's as annotations on the PR's lines
        `finding` the finding
        Returns its rule, scope and key, i.e "S039 GET /api/0/organizations/{org}/ 200:role"
        """
        return f"{finding.rule} {finding.scope} {finding.key}"
