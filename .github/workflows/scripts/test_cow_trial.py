from __future__ import annotations

import hashlib
import json
import sys
from contextlib import ExitStack
from pathlib import Path

import cow_metrics
import pytest
from cow_trial import REQUEST, report, summarize, trials, verify


def test_report_limits_peak_to_tests_and_compares_outcomes(tmp_path: Path) -> None:
    directory = tmp_path / "cow"
    directory.mkdir()
    (directory / "command.json").write_text('{"wall_s": 3, "cpu_s": 7}')
    (directory / "phases.json").write_text('{"cpu_s": {}, "common_collection_imports": ["x"]}')
    (directory / "outcomes.json").write_text('[["case", "passed"]]')
    (tmp_path / "resource-usage.jsonl").write_text(
        '{"phase":"setup","mem_used_pct":90}\n'
        '{"phase":"tests","mem_used_pct":44}\n'
        '{"phase":"tests","mem_used_pct":39}\n'
    )
    first = json.loads(report(directory))
    assert first["peak_used_pct"] == 44
    assert first["outcomes"] == {"passed": 1}
    assert first["common_imports"] == 1
    (directory / "outcomes.json").write_text('[["case", "skipped"]]')
    assert json.loads(report(directory))["sha256"] != first["sha256"]


def test_summary_excludes_nested_setup(tmp_path: Path) -> None:
    for name in ("controller", "gw0", "gw1"):
        phases = [
            "configure",
            "sentry_start",
            "django_start",
            "django_end",
            "sentry_end",
            "collection_start",
            "collection_end",
            "execution_start",
            "database_start",
            "database_ready",
            "execution_end",
            "finish",
        ]
        rows = [
            dict(phase=p, cpu_s=i, call_s=0.5, imports=["common", name])
            for i, p in enumerate(phases)
        ]
        (tmp_path / f"{name}-1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    summarize(tmp_path)
    result = json.loads((tmp_path / "phases.json").read_text())
    assert result["common_collection_imports"] == ["common"]
    cpu = result["cpu_s"]
    assert cpu["initialization"] == 15
    assert cpu["django_setup"] == 3
    assert cpu["sentry_excluding_django"] == 6
    assert cpu["worker_collection"] == cpu["worker_database"] == 2
    assert cpu["worker_execution"] == 6
    assert cpu["test_calls"] == 1


def test_setup_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cow_metrics, "OUTPUT", tmp_path)

    def django() -> None:
        pass

    def sentry() -> None:
        django()

    with ExitStack() as stack:
        cow_metrics.trace_setup(stack, {sentry.__code__: "sentry", django.__code__: "django"})
        sentry()
    sentry()
    assert sys.monitoring.get_tool(sys.monitoring.PROFILER_ID) is None
    (file,) = tmp_path.glob("*.jsonl")
    assert [json.loads(line)["phase"] for line in file.read_text().splitlines()] == [
        "sentry_start",
        "django_start",
        "django_end",
        "sentry_end",
    ]


def test_worker_metrics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cow_metrics, "OUTPUT", tmp_path)
    for worker in ["gw0", "gw1"]:
        monkeypatch.setattr(cow_metrics, "WORKER", worker)
        cow_metrics.record("configure")
        cow_metrics.record("finish", exitstatus=0)
        (file,) = tmp_path.glob(f"{worker}-*.jsonl")
        first, last = map(json.loads, file.read_text().splitlines())
        assert first["phase"] == "configure" and last["exitstatus"] == 0
        assert first["monotonic_ns"] <= last["monotonic_ns"]
        assert first["cpu_s"] <= last["cpu_s"]


def test_measures_one_full_and_one_selective_shard() -> None:
    full, selective = trials(REQUEST)
    assert (full["total"], full["selected"]) == (30, "")
    assert selective["total"] == 10
    root = Path(__file__).parents[3]
    files = (root / str(selective["selected"])).read_text().split()
    assert files and all((root / file).is_file() for file in files)


@pytest.mark.parametrize(
    "request_data",
    [
        [],
        [[8, False, "stock"]],
        [[4, 1, "stock"]],
        [[6, False, "unknown"]],
        [[7, True, "stock"]] * 2,
    ],
)
def test_invalid_trial(request_data: object) -> None:
    with pytest.raises(ValueError):
        trials(request_data)


def test_verify_requires_all_workers_and_executed_ids(tmp_path: Path) -> None:
    directory = tmp_path / "cow"
    directory.mkdir()
    expected = hashlib.sha256(b"case\n").hexdigest()
    rows = [{"phase": "collected", "sha256": expected}, {"phase": "finish", "exitstatus": 0}]
    worker = directory / "gw0-15.jsonl"
    worker.write_text("".join(json.dumps(row) + "\n" for row in rows))
    report = tmp_path / "pytest.json"
    passed = {"nodeid": "case", "outcome": "passed"}
    report.write_text(json.dumps({"exitcode": 0, "tests": [passed]}))
    verify(directory, 1)
    assert json.loads((directory / "outcomes.json").read_text()) == [["case", "passed"]]
    with pytest.raises(ValueError, match="worker"):
        verify(directory, 2)
    second = directory / "gw1-16.jsonl"
    second.write_text(worker.read_text().replace(expected, "different"))
    with pytest.raises(ValueError, match="collected different"):
        verify(directory, 2)
    second.unlink()
    report.write_text(json.dumps({"exitcode": 0, "tests": []}))
    with pytest.raises(ValueError, match="execution"):
        verify(directory, 1)
