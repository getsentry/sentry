"""S041-S048: what the decision-lint `api` rules in decisionModelLinter.config.ts found in a PR.

Reads the linter's `--format json` report, one entry per suite and file it asked a model about, and
turns the `api` suite's findings into rows for the PR comment. The other suites show as annotations
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar

from tools.api_guidelines.api_enforcement_tool import (
    ApiEnforcementTool,
    escape_workflow_data,
    escape_workflow_property,
)
from tools.api_guidelines.findings import (
    ApiEnforcementFinding,
    ApiEnforcementToolName,
    write_findings,
)
from tools.api_guidelines.rules import RULES, ApiRule

# the suite in decisionModelLinter.config.ts whose findings get rows
API_SUITE = "api"

# each `api` rule in decisionModelLinter.config.ts, by its name there
DECISION_LINT_RULES: dict[str, ApiRule] = {
    "addsNewOmittedFields": ApiRule.S041,
    "readsWebhookPayloadOutsideSerializer": ApiRule.S042,
    "returnsUnpaginatedList": ApiRule.S043,
    "replacesMembershipWithList": ApiRule.S044,
    "returnsNumericIdAsInteger": ApiRule.S045,
    "deletesInPut": ApiRule.S046,
    "reusesBroadScopeForNewFeature": ApiRule.S047,
    "makesExistingInputStricter": ApiRule.S048,
}


class DecisionLintCheckFailed(Exception):
    """The linter didn't finish, or couldn't check a file, so findings could be missing"""


class StepOutcome(StrEnum):
    """A workflow step's outcome, as steps.<id>.outcome gives it"""

    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


def findings_from_report(report: str, linter_succeeded: bool) -> list[ApiEnforcementFinding]:
    """The `api` suite's findings in a linter report
    `report` the linter's `--format json` output, which is empty when no file matched a suite
    `linter_succeeded` whether the linter exited 0. It also exits 1 after a finding at error
    severity, so a report with content is read either way
    Returns one finding per rule per file, in path then rule order. Raises DecisionLintCheckFailed
    when a call errored or the linter failed without a report, and ValueError for an `api` rule
    DECISION_LINT_RULES doesn't have
    """
    if not report.strip():
        # the linter exits 1 when it never started too, which leaves the report empty
        if not linter_succeeded:
            raise DecisionLintCheckFailed("The linter failed without writing a report")
        return []
    findings: list[ApiEnforcementFinding] = []
    calls: list[dict[str, Any]] = json.loads(report)
    for call in calls:
        if call["suite"] != API_SUITE:
            continue
        if "error" in call:
            raise DecisionLintCheckFailed(f"{call['path']} couldn't be checked: {call['error']}")
        # the linter left part of the file out to fit, but what it did read is still checked
        if call.get("truncated"):
            print(
                f"::notice file={escape_workflow_property(call['path'])}::Part of this file was "
                "left out to fit the model, so a finding there could be missing"
            )
        for finding in call["findings"]:
            rule = DECISION_LINT_RULES.get(finding["rule"])
            if rule is None:
                raise ValueError(
                    f"The `api` rule {finding['rule']} has no code. Add it to DECISION_LINT_RULES "
                    "in tools/api_guidelines/decision_lint.py, with its RuleConfig in rules.py"
                )
            locations = finding.get("locations") or []
            line: int | None = None
            if locations:
                line = locations[0]["line"]
            findings.append(
                ApiEnforcementFinding(
                    rule=rule,
                    path=finding["path"],
                    line=line,
                    # findings are per file, and the comment shows the scope when there's no line
                    scope=finding["path"],
                    key=None,
                    # findings are per file, so the endpoint isn't known
                    publish_status=None,
                )
            )
    findings.sort(key=lambda finding: (finding.path, finding.rule))
    return findings


@dataclass(frozen=True)
class DecisionLintApiEnforcementTool(ApiEnforcementTool):
    """What the decision-lint `api` rules found in the PR's changed files
    `report` the linter's `--format json` output
    `linter_succeeded` whether the linter exited 0
    """

    name: ClassVar[ApiEnforcementToolName] = ApiEnforcementToolName.DECISION_LINT
    rules: ClassVar[frozenset[ApiRule]] = frozenset(DECISION_LINT_RULES.values())

    report: Path
    linter_succeeded: bool

    def pr_findings(self) -> list[ApiEnforcementFinding]:
        """Returns the api suite's findings. Raises when the report is missing"""
        return findings_from_report(self.report.read_text(), self.linter_succeeded)

    def _format_finding(self, finding: ApiEnforcementFinding) -> str:
        """One finding as a github warning annotation, on its file and on its line when it has one
        `finding` the finding
        Returns a line like "::warning file=src/sentry/x.py,line=12,title=New API finding S045::S045 xyz"
        """
        rule = finding.rule
        config = RULES[rule]
        properties = f"file={escape_workflow_property(finding.path)}"
        if finding.line is not None:
            properties += f",line={finding.line}"
        properties += f",title=New API finding {rule}"
        message = f"{rule} {config.summary}. {config.fix}"
        return f"::warning {properties}::{escape_workflow_data(message)}"


def main(argv: Sequence[str] | None = None) -> int:
    """Reads the linter's report and writes the `api` suite's findings for the comment step
    `argv` the report, the file to write the rows to, and --linter-outcome
    Returns 1 when the linter couldn't check a file or failed without a report, so the comment
    shows the check as failed. A missing report raises, which fails the step the same way
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="the linter's --format json output")
    parser.add_argument("out", type=Path, help="where to write the findings rows")
    parser.add_argument(
        "--linter-outcome",
        required=True,
        type=StepOutcome,
        choices=list(StepOutcome),
        help="the linter step's outcome, from steps.<id>.outcome",
    )
    args = parser.parse_args(argv)

    tool = DecisionLintApiEnforcementTool(
        report=args.report, linter_succeeded=args.linter_outcome is StepOutcome.SUCCESS
    )
    try:
        findings = tool.pr_findings()
    except DecisionLintCheckFailed as error:
        print(f"::error::{escape_workflow_data(str(error))}")
        return 1
    tool.print_findings(findings)
    print(f"{len(findings)} decision-lint api findings")
    write_findings(args.out, findings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
