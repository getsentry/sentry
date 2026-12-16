from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from tools.api_guidelines.findings import ApiEnforcementFinding, ApiEnforcementToolName
from tools.api_guidelines.rules import ApiRule


class ApiEnforcementTool(ABC):
    """The base class every checker whose findings the PR comment posts inherits from. Each tool
    takes its inputs in its constructor, since what it can read depends on the job it runs in
    `name` the comment section it fills
    `rules` the rules its rows can have
    """

    name: ClassVar[ApiEnforcementToolName]
    rules: ClassVar[frozenset[ApiRule]]

    @abstractmethod
    def pr_findings(self) -> list[ApiEnforcementFinding]:
        """Returns the findings the PR adds"""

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
