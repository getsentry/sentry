from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from cow_trial import trials, verify


def test_matched_arms() -> None:
    matrix = trials(
        [
            [n, django, snuba]
            for n in (4, 6, 7)
            for django in (False, True)
            for snuba in ("stock", "control", "preload")
        ]
    )
    assert len(matrix) == 18
    assert matrix[0] == {"workers": 4, "django": False, "snuba": "stock"}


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
    verify(directory, 1, expected)
    assert json.loads((directory / "outcomes.json").read_text()) == [["case", "passed"]]
    with pytest.raises(ValueError, match="worker"):
        verify(directory, 2, expected)
    with pytest.raises(ValueError, match="collection"):
        verify(directory, 1, "different")
    report.write_text(json.dumps({"exitcode": 0, "tests": []}))
    with pytest.raises(ValueError, match="execution"):
        verify(directory, 1, expected)
