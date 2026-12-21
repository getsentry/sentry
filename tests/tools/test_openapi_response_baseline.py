from __future__ import annotations

import json  # noqa: S003 - tools tests run without the sentry package
from pathlib import Path

import pytest

from tools.openapi_response_baseline import main

TODAY = "2026-11-17"
PATH = "src/sentry/api/endpoints/example.py"


def _finding(scope: str, key: str, rule: str = "S036") -> dict[str, object]:
    return {
        "rule": rule,
        "path": PATH,
        "scope": scope,
        "key": key,
        "owner": "issues-feed",
        "publish_status": "public",
    }


def _report(
    tmp_path: Path, name: str, exercised: list[str], findings: list[dict[str, object]]
) -> Path:
    path = tmp_path / f"report-{name}.json"
    path.write_text(
        json.dumps({"exercised": [[PATH, scope] for scope in exercised], "findings": findings})
    )
    return path


def _entry(scope: str, key: str, rule: str = "S036", **fields: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "rule": rule,
        "path": PATH,
        "scope": scope,
        "key": key,
        "count": 1,
        "owner": "issues-feed",
        "publish_status": "public",
        "status": "debt-breaking",
        "reason": "new since the baseline",
        "first_seen": TODAY,
    }
    return entry | fields


def _write_exceptions(tmp_path: Path, entries: list[dict[str, object]]) -> Path:
    """Writes an exceptions.json as the last flake8 scan left it"""
    path = tmp_path / "exceptions.json"
    path.write_text(
        json.dumps(
            {"version": 1, "generated": "2026-11-01", "commit": "abc123", "entries": entries}
        )
    )
    return path


def _run(tmp_path: Path, *reports: Path) -> list[dict[str, object]]:
    output = tmp_path / "exceptions.json"
    assert main([*map(str, reports), "--output", str(output), "--date", TODAY]) == 0
    return json.loads(output.read_text())["entries"]


def test_adds_one_entry_per_signature(tmp_path: Path) -> None:
    _write_exceptions(tmp_path, [])
    a = _report(tmp_path, "gw0", ["A.get"], [_finding("A.get", "status:402")])
    b = _report(
        tmp_path,
        "gw1",
        ["A.get", "A.post"],
        [_finding("A.get", "status:402"), _finding("A.post", "status:202", rule="S037")],
    )

    assert _run(tmp_path, a, b) == [
        _entry("A.get", "status:402"),
        _entry("A.post", "status:202", rule="S037"),
    ]


def test_only_replaces_the_entries_of_exercised_endpoint_methods(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reviewed = _entry("A.get", "status:402", status="accepted", first_seen="2026-11-01")
    fixed = _entry("A.get", "status:409")
    untouched = _entry("B.get", "status:400")
    _write_exceptions(tmp_path, [reviewed, fixed, untouched])
    report = _report(tmp_path, "main", ["A.get"], [_finding("A.get", "status:402")])

    assert _run(tmp_path, report) == [reviewed, untouched]
    out = capsys.readouterr().out
    assert "0 new, 1 fixed" in out
    assert f"fixed  S036 {PATH} A.get status:409" in out


def test_keeps_other_rules_entries_of_an_exercised_endpoint_method(tmp_path: Path) -> None:
    flake8 = _entry("A.get", "query:id", rule="S026", reason="legacy: predates S026")
    _write_exceptions(tmp_path, [flake8])
    report = _report(tmp_path, "main", ["A.get"], [_finding("A.get", "status:402")])

    assert _run(tmp_path, report) == [flake8, _entry("A.get", "status:402")]


def test_keeps_the_last_scans_generated_and_commit(tmp_path: Path) -> None:
    output = _write_exceptions(tmp_path, [])
    report = _report(tmp_path, "main", ["A.get"], [_finding("A.get", "status:402")])

    _run(tmp_path, report)

    data = json.loads(output.read_text())
    assert (data["generated"], data["commit"]) == ("2026-11-01", "abc123")


def test_stops_without_exceptions_json(tmp_path: Path) -> None:
    report = _report(tmp_path, "main", ["A.get"], [_finding("A.get", "status:402")])

    assert main([str(report), "--output", str(tmp_path / "exceptions.json")]) == 1
