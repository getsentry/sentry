from __future__ import annotations

import json  # noqa: S003 - tools tests run without the sentry package
from pathlib import Path
from typing import Any

import pytest

from tools.api_guidelines.decision_lint import (
    DECISION_LINT_RULES,
    DecisionLintApiEnforcementTool,
    DecisionLintCheckFailed,
    findings_from_report,
    main,
)
from tools.api_guidelines.findings import ApiEnforcementFinding
from tools.api_guidelines.rules import RULES, ApiRule, RuleSource

SERIALIZER = "src/sentry/api/serializers/models/team.py"
ENDPOINT = "src/sentry/api/endpoints/team_details.py"


def finding(rule: str, path: str, *, line: int | None = None) -> dict[str, Any]:
    """A finding as the linter writes it, citing `line` when there is one"""
    linted: dict[str, Any] = {"path": path, "rule": rule}
    if line is not None:
        linted["locations"] = [{"line": line}]
    return linted


def call(
    path: str,
    findings: list[dict[str, Any]],
    *,
    suite: str = "api",
    error: str | None = None,
    truncated: bool = False,
) -> dict[str, Any]:
    """One call of the linter's report, asking `suite`'s rules about `path`"""
    linted: dict[str, Any] = {
        "suite": suite,
        "path": path,
        "findings": findings,
        "truncated": truncated,
    }
    if error is not None:
        linted["error"] = error
    return linted


def report(*calls: dict[str, Any]) -> str:
    return json.dumps(list(calls))


def test_an_api_finding_becomes_a_finding_on_its_file_and_line() -> None:
    linted = report(call(SERIALIZER, [finding("returnsNumericIdAsInteger", SERIALIZER, line=42)]))

    assert findings_from_report(linted, linter_succeeded=True) == [
        ApiEnforcementFinding(
            rule=ApiRule.S045,
            path=SERIALIZER,
            line=42,
            scope=SERIALIZER,
            key=None,
            publish_status=None,
        )
    ]


def test_a_finding_without_a_location_has_no_line() -> None:
    linted = report(call(ENDPOINT, [finding("returnsUnpaginatedList", ENDPOINT)]))

    assert findings_from_report(linted, linter_succeeded=True) == [
        ApiEnforcementFinding(
            rule=ApiRule.S043,
            path=ENDPOINT,
            line=None,
            scope=ENDPOINT,
            key=None,
            publish_status=None,
        )
    ]


def test_other_suites_are_left_to_annotations() -> None:
    linted = report(
        call(ENDPOINT, [finding("issuesOrRevokesTokenWithoutRecord", ENDPOINT)], suite="audit"),
        call(ENDPOINT, [finding("deletesInPut", ENDPOINT)]),
    )

    assert findings_from_report(linted, linter_succeeded=True) == [
        ApiEnforcementFinding(
            rule=ApiRule.S046,
            path=ENDPOINT,
            line=None,
            scope=ENDPOINT,
            key=None,
            publish_status=None,
        )
    ]


def test_findings_are_in_path_then_rule_order() -> None:
    linted = report(
        call(SERIALIZER, [finding("returnsNumericIdAsInteger", SERIALIZER)]),
        call(
            ENDPOINT,
            [finding("makesExistingInputStricter", ENDPOINT), finding("deletesInPut", ENDPOINT)],
        ),
    )

    rules: list[tuple[str, ApiRule]] = []
    for found in findings_from_report(linted, linter_succeeded=True):
        rules.append((found.path, found.rule))
    assert rules == [
        (ENDPOINT, ApiRule.S046),
        (ENDPOINT, ApiRule.S048),
        (SERIALIZER, ApiRule.S045),
    ]


def test_a_truncated_call_keeps_its_findings_with_a_notice(
    capsys: pytest.CaptureFixture[str],
) -> None:
    linted = report(
        call(SERIALIZER, [finding("returnsNumericIdAsInteger", SERIALIZER)], truncated=True)
    )

    assert findings_from_report(linted, linter_succeeded=True) == [
        ApiEnforcementFinding(
            rule=ApiRule.S045,
            path=SERIALIZER,
            line=None,
            scope=SERIALIZER,
            key=None,
            publish_status=None,
        )
    ]
    assert capsys.readouterr().out == (
        f"::notice file={SERIALIZER}::Part of this file was left out to fit the model, so a "
        "finding there could be missing\n"
    )


def test_a_call_that_errored_fails_the_check() -> None:
    linted = report(call(ENDPOINT, [], error="request timed out"))

    with pytest.raises(DecisionLintCheckFailed, match="team_details.py couldn't be checked"):
        findings_from_report(linted, linter_succeeded=True)


def test_an_api_rule_without_a_code_raises() -> None:
    linted = report(call(ENDPOINT, [finding("returnsSomethingNew", ENDPOINT)]))

    with pytest.raises(ValueError, match="returnsSomethingNew has no code"):
        findings_from_report(linted, linter_succeeded=True)


def test_every_code_is_a_decision_lint_rule() -> None:
    decision_lint_rules: set[ApiRule] = set()
    for rule, config in RULES.items():
        if config.source == RuleSource.DECISION_LINT:
            decision_lint_rules.add(rule)

    assert set(DECISION_LINT_RULES.values()) == decision_lint_rules


def test_an_annotation_is_on_the_finding_s_line() -> None:
    tool = DecisionLintApiEnforcementTool(report=Path("report.json"), linter_succeeded=True)
    found = ApiEnforcementFinding(
        rule=ApiRule.S045, path=SERIALIZER, line=42, scope=SERIALIZER, key=None, publish_status=None
    )

    assert tool._format_finding(found) == (
        f"::warning file={SERIALIZER},line=42,title=New API finding S045::S045 a numeric ID is "
        "returned as an integer. Return it as a string, i.e. `str(obj.id)`. If the field "
        "already existed, keep its type."
    )


def test_an_annotation_without_a_line_is_on_the_file() -> None:
    tool = DecisionLintApiEnforcementTool(report=Path("report.json"), linter_succeeded=True)
    found = ApiEnforcementFinding(
        rule=ApiRule.S046, path=ENDPOINT, line=None, scope=ENDPOINT, key=None, publish_status=None
    )

    assert tool._format_finding(found) == (
        f"::warning file={ENDPOINT},title=New API finding S046::S046 a PUT deletes the object. "
        "Move the delete into a `DELETE` method."
    )


def test_main_writes_the_rows_for_the_comment_step(tmp_path: Path) -> None:
    linted = tmp_path / "report.json"
    linted.write_text(report(call(ENDPOINT, [finding("deletesInPut", ENDPOINT, line=7)])))
    out = tmp_path / "rows.json"

    assert main([str(linted), str(out), "--linter-outcome=success"]) == 0

    rows = json.loads(out.read_text())
    assert len(rows) == 1
    assert rows[0]["rule"] == "S046"
    assert rows[0]["path"] == ENDPOINT
    assert rows[0]["line"] == 7
    assert rows[0]["scope"] == ENDPOINT
    assert rows[0]["key"] is None
    assert rows[0]["publish_status"] is None
    assert rows[0]["title"] == "PUT that deletes the object"


def test_main_writes_no_rows_for_an_empty_report(tmp_path: Path) -> None:
    linted = tmp_path / "report.json"
    linted.write_text("")
    out = tmp_path / "rows.json"

    assert main([str(linted), str(out), "--linter-outcome=success"]) == 0
    assert json.loads(out.read_text()) == []


def test_main_fails_when_a_call_errored(tmp_path: Path) -> None:
    linted = tmp_path / "report.json"
    linted.write_text(report(call(ENDPOINT, [], error="request timed out")))

    assert main([str(linted), str(tmp_path / "rows.json"), "--linter-outcome=success"]) == 1


def test_main_raises_without_a_report(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        main(
            [str(tmp_path / "report.json"), str(tmp_path / "rows.json"), "--linter-outcome=success"]
        )


def test_main_fails_for_an_empty_report_from_a_failed_linter(tmp_path: Path) -> None:
    linted = tmp_path / "report.json"
    linted.write_text("")

    assert main([str(linted), str(tmp_path / "rows.json"), "--linter-outcome=failure"]) == 1


def test_main_writes_the_rows_of_a_failed_linter_s_report(tmp_path: Path) -> None:
    linted = tmp_path / "report.json"
    linted.write_text(report(call(ENDPOINT, [finding("deletesInPut", ENDPOINT, line=7)])))
    out = tmp_path / "rows.json"

    assert main([str(linted), str(out), "--linter-outcome=failure"]) == 0

    rows = json.loads(out.read_text())
    assert len(rows) == 1
    assert rows[0]["rule"] == "S046"
    assert rows[0]["line"] == 7
