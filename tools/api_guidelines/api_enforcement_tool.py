from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from tools.api_guidelines.findings import ApiEnforcementFindingRow, ApiEnforcementToolName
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
    def pr_findings(self) -> list[ApiEnforcementFindingRow]:
        """Returns the findings the PR adds, as rows for the comment step"""
