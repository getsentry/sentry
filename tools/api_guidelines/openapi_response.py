"""The OpenAPI response check's findings, from the reports a test run with
SENTRY_OPENAPI_RESPONSE_CHECK=report writes"""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

from tools.api_guidelines.baseline import (
    ApiEnforcementBaselineFinding,
    ApiEnforcementEndpointMethodCoverage,
    ApiEnforcementRepoFindings,
)
from tools.api_guidelines.rules import OPENAPI_RESPONSE_RULES, ApiRule
from tools.api_guidelines.signature import BaselineSignature
from tools.flake8_plugin import PublishStatus

# src/sentry/testutils/pytest/openapi_responses.py writes one report per pytest process here, and
# empties it at the start of each run. CI downloads each shard's reports into a folder in it, since
# every shard names its reports report-gw0.json and on
REPORT_DIR = Path(".artifacts/openapi-response-check")
# the report shape this reads. Keep in sync with REPORT_VERSION in openapi_responses.py
REPORT_VERSION = 2


def read_reports(report_dir: Path) -> dict[Path, dict[str, Any]]:
    """The reports a test run wrote
    `report_dir` the folder they're in, or in folders under
    Returns {path: report} for each report-*.json, or none when the run didn't check any
    responses. Raises ValueError on a report from an older version of the check, since it's
    missing fields this reads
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
        reports[path] = report
    return reports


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


def repo_findings(reports: tuple[dict[str, Any], ...]) -> ApiEnforcementRepoFindings:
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
    for signature, finding in _unique_findings(reports):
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
            rules=OPENAPI_RESPONSE_RULES, scopes=frozenset(exercised)
        ),
    )
