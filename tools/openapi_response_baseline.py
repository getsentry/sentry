"""Records the undocumented responses a test run found in exceptions.json.

Run the tests with SENTRY_OPENAPI_RESPONSE_CHECK=report first. Each pytest process writes a
report, and this merges them. Only the S036 and S037 entries of endpoint methods the run's tests
called are replaced, so running one test file updates that file's endpoints and leaves the rest
alone, including every other rule's entries. A replaced entry keeps its reviewed status, reason and
first_seen.
"""

from __future__ import annotations

import argparse
import json  # noqa: S003 - tools run without the sentry package
import sys
from datetime import date
from pathlib import Path
from typing import Any

from tools.api_guidelines.baseline import (
    ApiEnforcementBaselineFinding,
    ApiEnforcementEndpointMethodCoverage,
    ApiEnforcementRepoFindings,
    build_baseline_entries,
    merge_covered_entries,
)
from tools.api_guidelines.entries import EXCEPTIONS_PATH, describe_entry, diff_entries
from tools.api_guidelines.rules import OPENAPI_RESPONSE_RULES, ApiRule
from tools.api_guidelines.signature import BaselineSignature
from tools.flake8_plugin import PublishStatus

REPO_ROOT = Path(__file__).resolve().parents[1]
# src/sentry/testutils/pytest/openapi_responses.py writes the reports and reads the baseline
REPORT_DIR = REPO_ROOT / ".artifacts/openapi-response-check"
BASELINE_PATH = REPO_ROOT / EXCEPTIONS_PATH


def repo_findings(reports: list[dict[str, Any]]) -> ApiEnforcementRepoFindings:
    """The undocumented responses a test run found
    `reports` the report-*.json files of the run
    Returns one finding per undocumented response, however many workers got it, covering the
    endpoint methods the run called
    """
    exercised: set[tuple[str, str]] = set()
    for report in reports:
        for path, scope in report["exercised"]:
            exercised.add((path, scope))

    findings: list[ApiEnforcementBaselineFinding] = []
    seen: set[BaselineSignature] = set()
    for report in reports:
        for finding in report["findings"]:
            rule = ApiRule(finding["rule"])
            signature = BaselineSignature(
                rule=rule, path=finding["path"], scope=finding["scope"], key=finding["key"]
            )
            if signature in seen:
                continue
            seen.add(signature)
            findings.append(
                ApiEnforcementBaselineFinding(
                    rule=rule,
                    path=finding["path"],
                    scope=finding["scope"],
                    key=finding["key"],
                    owner=finding["owner"],
                    # raises on a value ApiPublishStatus doesn't have, so it can't reach the file
                    publish_status=PublishStatus(finding["publish_status"]),
                )
            )

    return ApiEnforcementRepoFindings(
        findings=findings,
        coverage=ApiEnforcementEndpointMethodCoverage(
            rules=OPENAPI_RESPONSE_RULES, scopes=frozenset(exercised)
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "reports", nargs="*", type=Path, help=f"report files (default: {REPORT_DIR}/report-*.json)"
    )
    parser.add_argument("--output", type=Path, default=BASELINE_PATH)
    parser.add_argument("--date", default=date.today().isoformat())
    args = parser.parse_args(argv)

    paths: list[Path] = args.reports or sorted(REPORT_DIR.glob("report-*.json"))
    if not paths:
        print(
            "No reports. Run the tests with SENTRY_OPENAPI_RESPONSE_CHECK=report first.",
            file=sys.stderr,
        )
        return 1
    if not args.output.exists():
        print(f"{args.output} not found. Run `make api-baseline` first.", file=sys.stderr)
        return 1

    reports: list[dict[str, Any]] = []
    for path in paths:
        reports.append(json.loads(path.read_text()))

    data = json.loads(args.output.read_text())
    old_entries: list[dict[str, object]] = data["entries"]
    repo = repo_findings(reports)
    entries = merge_covered_entries(
        new_entries=build_baseline_entries(repo.findings, today=args.date),
        old_entries=old_entries,
        coverages=[repo.coverage],
    )
    # generated and commit say what the last flake8 scan saw, so only the entries change
    data["entries"] = entries
    args.output.write_text(json.dumps(data, indent=2) + "\n")

    added, removed, _changed = diff_entries(old_entries=old_entries, new_entries=entries)
    print(f"{args.output} has {len(entries)} entries: {len(added)} new, {len(removed)} fixed")
    for entry in added:
        print(f"    new    {describe_entry(entry)}")
    for entry in removed:
        print(f"    fixed  {describe_entry(entry)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
