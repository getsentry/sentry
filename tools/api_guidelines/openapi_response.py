"""The OpenAPI response check's findings, from the reports a test run with
SENTRY_OPENAPI_RESPONSE_CHECK=report writes: the new ones a PR's tests got, for the PR comment, and
every one a run got, for exceptions.json"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from tools.api_guidelines.api_enforcement_tool import ApiEnforcementTool
from tools.api_guidelines.baseline import (
    ApiEnforcementBaselineFinding,
    ApiEnforcementEndpointMethodCoverage,
    ApiEnforcementRepoFindings,
)
from tools.api_guidelines.entries import EXCEPTIONS_PATH
from tools.api_guidelines.findings import (
    ApiEnforcementFinding,
    ApiEnforcementToolName,
    write_findings,
)
from tools.api_guidelines.rules import OPENAPI_RESPONSE_RULES, ApiRule
from tools.api_guidelines.signature import BaselineSignature
from tools.flake8_plugin import PublishStatus

_REPO_ROOT = Path(__file__).resolve().parents[2]
# src/sentry/testutils/pytest/openapi_responses.py writes one report per pytest process here, and
# empties it at the start of each run. CI downloads each shard's reports into a folder in it, since
# every shard names its reports report-gw0.json and on
REPORT_DIR = Path(".artifacts/openapi-response-check")
# the reports of master's latest backend run, which the PR's findings job downloads here
MASTER_REPORT_DIR = Path(".artifacts/openapi-response-check-master")
# the report shape this reads. Keep in sync with REPORT_VERSION in openapi_responses.py
REPORT_VERSION = 2
# .github/workflows/api-findings-comment.yml looks the rows up by this name
FINDINGS_PATH = Path(".artifacts/api-findings-openapi-response.json")


class OpenApiResponseCheckFailed(Exception):
    """A report says the check couldn't run, i.e the schema didn't build, so the run's other
    reports don't cover every response it got"""


def read_reports(report_dir: Path) -> dict[Path, dict[str, Any]]:
    """The reports a test run wrote
    `report_dir` the folder they're in, or in folders under
    Returns {path: report} for each report-*.json, or none when the run didn't check any
    responses. Raises ValueError on a report from an older version of the check, since it's
    missing fields this reads, and OpenApiResponseCheckFailed on one that says the check
    couldn't run
    """
    reports: dict[Path, dict[str, Any]] = {}
    for path in sorted(report_dir.rglob("report-*.json")):
        report = json.loads(path.read_text())
        version = report.get("version")
        if version != REPORT_VERSION:
            raise ValueError(
                f"{path} is a version {version} report and this reads version {REPORT_VERSION}. "
                "Run the tests with SENTRY_OPENAPI_RESPONSE_CHECK=report again"
            )
        if "error" in report:
            raise OpenApiResponseCheckFailed(
                f"{path} says the check couldn't run: {report['error']}"
            )
        reports[path] = report
    return reports


def _merge_base_exceptions(root: Path, merge_base: str) -> str:
    """exceptions.json at the merge base
    `root` the checkout, which has fetched the merge base
    `merge_base` the commit the PR branched from
    Returns its contents. Raises FileNotFoundError when git can't show it, most likely because
    the merge base wasn't fetched
    """
    result = subprocess.run(
        ["git", "-C", str(root), "show", f"{merge_base}:{EXCEPTIONS_PATH}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise FileNotFoundError(
            f"Couldn't read {EXCEPTIONS_PATH} at {merge_base}, was the merge base fetched? "
            f"{result.stderr.strip()}"
        )
    return result.stdout


def _signature(item: dict[str, Any]) -> BaselineSignature:
    """The signature of a report finding or an exceptions.json entry"""
    return BaselineSignature(
        rule=ApiRule(item["rule"]), path=item["path"], scope=item["scope"], key=item["key"]
    )


def _unique_findings(
    reports: tuple[dict[str, Any], ...],
) -> Generator[tuple[BaselineSignature, dict[str, Any]]]:
    """Each finding in the reports once, however many workers got it
    `reports` the report-*.json files of a test run
    Yields (signature, finding) pairs, in the reports' order
    """
    seen: set[BaselineSignature] = set()
    for report in reports:
        for finding in report["findings"]:
            signature = _signature(finding)
            if signature not in seen:
                seen.add(signature)
                yield signature, finding


def baselined_signatures(root: Path, merge_base: str) -> set[BaselineSignature]:
    """The S036/S037 entries in the merge base's or the head's exceptions.json. The merge base's
    keep a PR in a stack from being blamed for the findings of the PRs below it, and the head's
    let an author record an exception on the PR itself
    `root` the checkout, which has fetched the merge base
    `merge_base` the commit the PR branched from
    Returns their signatures. Raises FileNotFoundError when the merge base's exceptions.json can't
    be read, since every finding would otherwise read as new
    """
    entries: list[dict[str, Any]] = json.loads(_merge_base_exceptions(root, merge_base))["entries"]
    entries += json.loads((root / EXCEPTIONS_PATH).read_text())["entries"]

    signatures: set[BaselineSignature] = set()
    for entry in entries:
        if entry["rule"] in OPENAPI_RESPONSE_RULES:
            signatures.add(_signature(entry))
    return signatures


@dataclass(frozen=True)
class OpenApiResponseApiEnforcementTool(ApiEnforcementTool):
    """The undocumented responses and mismatched bodies a test run got, from the response check's
    reports. Build it with for_pr() or for_repo(), since each method needs its own inputs
    `reports` the report-*.json files of the run
    `root` the checkout, for pr_findings() to read the merge base's exceptions.json
    `merge_base` the commit the PR branched from, for pr_findings()
    `master_reports` the reports of master's latest backend run, for pr_findings()
    """

    name: ClassVar[ApiEnforcementToolName] = ApiEnforcementToolName.OPENAPI_RESPONSE
    rules: ClassVar[frozenset[ApiRule]] = OPENAPI_RESPONSE_RULES

    reports: tuple[dict[str, Any], ...]
    root: Path | None = None
    merge_base: str | None = None
    master_reports: tuple[dict[str, Any], ...] = ()

    @classmethod
    def for_pr(
        cls,
        root: Path,
        merge_base: str,
        reports: tuple[dict[str, Any], ...],
        master_reports: tuple[dict[str, Any], ...],
    ) -> OpenApiResponseApiEnforcementTool:
        """The tool for pr_findings()
        `root` the checkout, which has fetched the merge base
        `merge_base` the commit the PR branched from
        `reports` the report-*.json files of the PR's backend test run
        `master_reports` the reports of master's latest backend run, or none when there weren't any
        """
        return cls(reports=reports, root=root, merge_base=merge_base, master_reports=master_reports)

    @classmethod
    def for_repo(cls, reports: tuple[dict[str, Any], ...]) -> OpenApiResponseApiEnforcementTool:
        """The tool for repo_findings()
        `reports` the report-*.json files of the run
        """
        return cls(reports=reports)

    def pr_findings(self) -> list[ApiEnforcementFinding]:
        """Returns the findings that aren't in exceptions.json (merge base or head) or master's
        latest reports, one per signature
        """
        if self.root is None or self.merge_base is None:
            raise ValueError(
                "pr_findings() needs root and merge_base, build the tool with for_pr()"
            )
        baselined = baselined_signatures(self.root, self.merge_base)
        for signature, _finding in _unique_findings(self.master_reports):
            baselined.add(signature)

        findings: list[ApiEnforcementFinding] = []
        for signature, finding in _unique_findings(self.reports):
            if signature in baselined:
                continue
            findings.append(
                ApiEnforcementFinding(
                    rule=signature.rule,
                    path=signature.path,
                    line=finding["line"],
                    scope=signature.scope,
                    key=signature.key,
                    publish_status=PublishStatus(finding["publish_status"]),
                )
            )
        return findings

    def repo_findings(self) -> ApiEnforcementRepoFindings:
        """Returns one finding per undocumented response, however many workers got it, covering
        the endpoint methods the run called
        """
        exercised: set[tuple[str, str]] = set()
        for report in self.reports:
            for path, scope in report["exercised"]:
                exercised.add((path, scope))

        findings: list[ApiEnforcementBaselineFinding] = []
        for signature, finding in _unique_findings(self.reports):
            findings.append(
                ApiEnforcementBaselineFinding(
                    rule=signature.rule,
                    path=signature.path,
                    scope=signature.scope,
                    key=signature.key,
                    owner=finding["owner"],
                    # raises on a value ApiPublishStatus doesn't have, so it can't reach the file
                    publish_status=PublishStatus(finding["publish_status"]),
                )
            )

        return ApiEnforcementRepoFindings(
            findings=findings,
            coverage=ApiEnforcementEndpointMethodCoverage(
                rules=self.rules, scopes=frozenset(exercised)
            ),
        )


def main(root: Path = _REPO_ROOT) -> int:
    """Prints the findings in the PR's response check reports that are new, see pr_findings(),
    and writes them to FINDINGS_PATH
    `root` the checkout, which has fetched MERGE_BASE and downloaded the PR's reports to
    REPORT_DIR and master's to MASTER_REPORT_DIR
    Returns 1 when a shard couldn't run the check or the merge base's exceptions.json can't be
    read, so the PR comment says the check couldn't run
    """
    try:
        reports = read_reports(root / REPORT_DIR)
    except OpenApiResponseCheckFailed as error:
        print(f"{error}. No responses were checked")
        return 1
    # no backend tests ran, so the PR can't have added a finding
    if not reports:
        print("No response check reports, so there's nothing to check")
        return 0

    merge_base = os.environ.get("MERGE_BASE")
    if not merge_base:
        print("No merge base, so no responses were checked")
        return 1

    try:
        master_reports = read_reports(root / MASTER_REPORT_DIR)
        if not master_reports:
            print(
                "::notice::No reports from master's latest backend run, so a finding "
                "exceptions.json doesn't have yet can show as new"
            )
    except OpenApiResponseCheckFailed as error:
        print(f"::notice::Master's reports weren't used: {error}")
        master_reports = {}

    tool = OpenApiResponseApiEnforcementTool.for_pr(
        root=root,
        merge_base=merge_base,
        reports=tuple(reports.values()),
        master_reports=tuple(master_reports.values()),
    )
    try:
        findings = tool.pr_findings()
    except FileNotFoundError as error:
        print(f"{error} No responses were checked")
        return 1
    tool.print_findings(findings)
    print(f"{len(findings)} new undocumented responses")
    write_findings(root / FINDINGS_PATH, findings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
