from __future__ import annotations

from tools.api_guidelines.api_enforcement_tool import ApiEnforcementTool
from tools.api_guidelines.check_new import Flake8ApiEnforcementTool
from tools.api_guidelines.decision_lint import DecisionLintApiEnforcementTool
from tools.api_guidelines.openapi_response import OpenApiResponseApiEnforcementTool
from tools.api_guidelines.schema_diff import SchemaDiffApiEnforcementTool

# every tool, so the registry tests check the rules each one posts. Kept out of
# api_enforcement_tool.py, since every tool imports the base class from there
API_ENFORCEMENT_TOOLS: tuple[type[ApiEnforcementTool], ...] = (
    Flake8ApiEnforcementTool,
    SchemaDiffApiEnforcementTool,
    OpenApiResponseApiEnforcementTool,
    DecisionLintApiEnforcementTool,
)
