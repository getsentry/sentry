from __future__ import annotations

from typing import ClassVar, Protocol

from tools.api_guidelines.check_new import Flake8ApiEnforcementTool
from tools.api_guidelines.findings import ApiEnforcementFindingRow, ApiEnforcementToolName
from tools.api_guidelines.rules import ApiRule
from tools.api_guidelines.schema_diff import SchemaDiffApiEnforcementTool


class ApiEnforcementTool(Protocol):
    """The interface every checker whose findings the PR comment posts follows. Each tool takes
    its inputs in its constructor, since what it can read depends on the job it runs in
    `name` the comment section it fills
    `rules` the rules its rows can have
    """

    name: ClassVar[ApiEnforcementToolName]
    rules: ClassVar[frozenset[ApiRule]]

    def pr_findings(self) -> list[ApiEnforcementFindingRow]:
        """Returns the findings the PR adds, as rows for the comment step"""
        ...


# every tool, so the registry tests check the rules each one posts
TOOLS: tuple[type[ApiEnforcementTool], ...] = (
    Flake8ApiEnforcementTool,
    SchemaDiffApiEnforcementTool,
)
