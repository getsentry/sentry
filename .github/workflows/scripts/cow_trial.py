#!/usr/bin/env python3
"""Expand explicit trial requests and reject incomplete backend observations."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

EXPECTED = "ba23431e3bbfa8d4024ad82fdd70b307d8cb9b9b7c991cd3751261b9f0cdd65d"


def trials(request: object) -> list[dict[str, object]]:
    if not isinstance(request, list) or not 1 <= len(request) <= 18:
        raise ValueError("request 1 to 18 distinct trials")
    result = []
    for row in request:
        match row:
            case [int(workers), bool(django), snuba] if workers in (4, 6, 7) and snuba in (
                "stock",
                "control",
                "preload",
            ):
                trial = {"workers": workers, "django": django, "snuba": snuba}
            case _:
                raise ValueError(f"invalid trial {row!r}")
        if trial in result:
            raise ValueError("duplicate trial")
        result.append(trial)
    return result


def verify(directory: Path, workers: int, expected: str) -> None:
    files = list(directory.glob("gw*-*.jsonl"))
    if len(files) != workers or {f.name.split("-")[0] for f in files} != {
        f"gw{i}" for i in range(workers)
    }:
        raise ValueError("missing or restarted worker")
    for file in files:
        rows = [json.loads(line) for line in file.read_text().splitlines()]
        if [r["sha256"] for r in rows if r["phase"] == "collected"] != [expected]:
            raise ValueError(f"collection drift in {file}")
        if rows[-1]["phase"] != "finish" or rows[-1]["exitstatus"] != 0:
            raise ValueError(f"incomplete worker {file}")
    report = json.loads((directory.parent / "pytest.json").read_text())
    outcomes = sorted((test["nodeid"], test["outcome"]) for test in report["tests"])
    digest = hashlib.sha256("".join(f"{node}\n" for node, _ in outcomes).encode()).hexdigest()
    if report["exitcode"] or digest != expected:
        raise ValueError("execution differs from the pinned collection")
    temporary = directory / "outcomes.tmp"
    temporary.write_text(json.dumps(outcomes))
    temporary.replace(directory / "outcomes.json")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["select"]:
            request = json.loads(Path(__file__).with_name("cow-trial.json").read_text())
            print("trials=" + json.dumps({"include": trials(request)}))
        case ["verify"]:
            verify(Path(".artifacts/cow"), int(os.environ["XDIST_WORKERS"]), EXPECTED)
        case _:
            raise SystemExit("expected select or verify")
