from __future__ import annotations

import json  # noqa: S003 - tools tests run without the sentry package
import subprocess
from pathlib import Path
from typing import Any
from unittest import mock

from tools.api_guidelines import openapi_response
from tools.api_guidelines.openapi_response import OpenApiResponseApiEnforcementTool, main
from tools.api_guidelines.rules import ApiRule

PATH = "src/sentry/api/endpoints/example.py"


def _finding(key: str, rule: str = "S036") -> dict[str, Any]:
    return {
        "rule": rule,
        "path": PATH,
        "scope": "ExampleEndpoint.get",
        "key": key,
        "owner": "issues-feed",
        "publish_status": "public",
        "line": 12,
    }


def _report(*findings: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": openapi_response.REPORT_VERSION,
        "exercised": [[PATH, "ExampleEndpoint.get"]],
        "findings": list(findings),
    }


def _entry(key: str) -> dict[str, object]:
    return {"rule": "S036", "path": PATH, "scope": "ExampleEndpoint.get", "key": key}


def _commit(repo: Path, files: dict[str, object]) -> str:
    """Commits these files to `repo` as JSON, making it a git checkout if it isn't one
    Returns the commit's sha
    """
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    git += ["-c", "core.hooksPath=/dev/null"]
    if not (repo / ".git").exists():
        subprocess.run([*git, "init", "-q"], check=True)
    for path, data in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(json.dumps(data))
        subprocess.run([*git, "add", path], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    result = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def test_pr_findings_are_the_ones_the_merge_base_didnt_baseline(tmp_path: Path) -> None:
    merge_base = _commit(
        tmp_path, {"api_exceptions/exceptions.json": {"entries": [_entry("status:404")]}}
    )
    # two workers got the same new response, which is one finding
    reports = (
        _report(_finding("status:404"), _finding("status:402")),
        _report(_finding("status:402")),
    )

    findings = OpenApiResponseApiEnforcementTool.for_pr(
        tmp_path, merge_base, reports, ()
    ).pr_findings()

    keys: list[str | None] = []
    for finding in findings:
        keys.append(finding.key)
    assert keys == ["status:402"]
    assert (findings[0].rule, findings[0].line) == (ApiRule.S036, 12)


def test_pr_findings_leave_out_an_exception_the_pr_recorded(tmp_path: Path) -> None:
    merge_base = _commit(tmp_path, {"api_exceptions/exceptions.json": {"entries": []}})
    # the PR recorded the response in exceptions.json, so only its head has it
    (tmp_path / "api_exceptions/exceptions.json").write_text(
        json.dumps({"entries": [_entry("status:402")]})
    )
    reports = (_report(_finding("status:402"), _finding("status:409")),)

    findings = OpenApiResponseApiEnforcementTool.for_pr(
        tmp_path, merge_base, reports, ()
    ).pr_findings()

    keys: list[str | None] = []
    for finding in findings:
        keys.append(finding.key)
    assert keys == ["status:409"]


def test_pr_findings_leave_out_what_master_already_has(tmp_path: Path) -> None:
    merge_base = _commit(tmp_path, {"api_exceptions/exceptions.json": {"entries": []}})
    # master got the 402 too, before exceptions.json recorded it, so it isn't the PR's
    master_reports = (_report(_finding("status:402")),)
    reports = (_report(_finding("status:402"), _finding("status:409")),)

    tool = OpenApiResponseApiEnforcementTool.for_pr(tmp_path, merge_base, reports, master_reports)

    keys: list[str | None] = []
    for finding in tool.pr_findings():
        keys.append(finding.key)
    assert keys == ["status:409"]


def test_main_writes_nothing_without_reports(tmp_path: Path) -> None:
    assert main(root=tmp_path) == 0
    assert not (tmp_path / openapi_response.FINDINGS_PATH).exists()


def test_main_fails_when_a_shard_couldnt_run_the_check(tmp_path: Path) -> None:
    report_dir = tmp_path / openapi_response.REPORT_DIR / "openapi-response-check-v2-1-0"
    report_dir.mkdir(parents=True)
    (report_dir / "report-gw0.json").write_text(
        json.dumps({"version": openapi_response.REPORT_VERSION, "error": "spectacular failed"})
    )

    assert main(root=tmp_path) == 1


def test_main_fails_when_the_merge_base_has_no_exceptions_json(tmp_path: Path) -> None:
    merge_base = _commit(tmp_path, {"README.json": {}})
    report_dir = tmp_path / openapi_response.REPORT_DIR
    report_dir.mkdir(parents=True)
    (report_dir / "report-gw0.json").write_text(json.dumps(_report(_finding("status:402"))))

    with mock.patch.dict("os.environ", {"MERGE_BASE": merge_base}):
        assert main(root=tmp_path) == 1


def test_main_writes_the_new_findings(tmp_path: Path) -> None:
    merge_base = _commit(tmp_path, {"api_exceptions/exceptions.json": {"entries": []}})
    report_dir = tmp_path / openapi_response.REPORT_DIR
    report_dir.mkdir(parents=True)
    (report_dir / "report-gw0.json").write_text(json.dumps(_report(_finding("status:402"))))

    with mock.patch.dict("os.environ", {"MERGE_BASE": merge_base}):
        assert main(root=tmp_path) == 0

    rows = json.loads((tmp_path / openapi_response.FINDINGS_PATH).read_text())
    assert (rows[0]["rule"], rows[0]["key"], rows[0]["line"]) == ("S036", "status:402", 12)
