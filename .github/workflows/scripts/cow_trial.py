#!/usr/bin/env python3
"""Expand explicit trial requests and reject incomplete backend observations."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

EXPECTED = "ba23431e3bbfa8d4024ad82fdd70b307d8cb9b9b7c991cd3751261b9f0cdd65d"


def trials(request: object) -> list[dict[str, object]]:
    if request != "django-four-workers-five-pairs-v2":
        raise ValueError("expected the fixed Django comparison")
    return [
        {"pair": pair, "django": django}
        for pair in range(1, 6)
        for django in ((False, True) if pair % 2 else (True, False))
    ]


def summarize(directory: Path, prefork: bool) -> None:
    cpu: dict[str, float] = defaultdict(float)
    shared: set[str] | None = None
    if prefork:
        cpu["preload"] = json.loads((directory / "preload.json").read_text())
    (controller,) = directory.glob("controller-*.jsonl")
    for file in [controller, *directory.glob("gw*-*.jsonl")]:
        rows = [json.loads(line) for line in file.read_text().splitlines()]
        times = {row["phase"]: row["cpu_s"] for row in rows}
        for phase in ("django_start", "django_end", "sentry_start", "sentry_end"):
            if sum(row["phase"] == phase for row in rows) != 1:
                raise ValueError(f"ambiguous {phase} in {file}")
        django = times["django_end"] - times["django_start"]
        sentry = times["sentry_end"] - times["sentry_start"]
        cpu["startup_through_plugin_loading"] += times["configure"]
        cpu["django_setup"] += django
        cpu["sentry_excluding_django"] += sentry - django
        cpu["other_setup"] += times["collection_start"] - times["configure"] - sentry
        cpu["initialization"] += times["collection_start"]
        if file != controller:
            cpu["worker_collection"] += times["collection_end"] - times["collection_start"]
            cpu["worker_execution"] += times["execution_end"] - times["execution_start"]
            cpu["test_calls"] += rows[-1]["call_s"]
            (imports,) = [set(row["imports"]) for row in rows if row["phase"] == "collection_end"]
            shared = imports if shared is None else shared & imports
    cpu["initialization"] += cpu["preload"]
    summary = {"cpu_s": dict(cpu), "common_collection_imports": sorted(shared or ())}
    (directory / "phases.json").write_text(json.dumps(summary, indent=2))


def report(directory: Path) -> str:
    command = json.loads((directory / "command.json").read_text())
    phases = json.loads((directory / "phases.json").read_text())
    outcomes = (directory / "outcomes.json").read_bytes()
    samples = directory.parent / "resource-usage.jsonl"
    with samples.open() as stream:
        peak = max(
            sample["mem_used_pct"]
            for sample in map(json.loads, stream)
            if sample.get("phase") == "tests" and "mem_used_pct" in sample
        )
    return json.dumps(
        {
            **command,
            "phases_s": phases["cpu_s"],
            "common_imports": len(phases["common_collection_imports"]),
            "peak_used_pct": peak,
            "outcomes": Counter(result for _, result in json.loads(outcomes)),
            "sha256": hashlib.sha256(outcomes).hexdigest(),
        }
    )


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
        case ["run"]:
            if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get(
                "RUNNER_ENVIRONMENT"
            ) != "github-hosted":
                raise SystemExit("requires a disposable GitHub-hosted runner")
            start = time.monotonic()
            result = subprocess.run([".github/workflows/scripts/run-backend-tests.sh"])
            elapsed = time.monotonic() - start
            usage = os.times()
            directory = Path(".artifacts/cow")
            directory.mkdir(parents=True, exist_ok=True)
            cpu_s = usage.children_user + usage.children_system
            (directory / "command.json").write_text(json.dumps({"wall_s": elapsed, "cpu_s": cpu_s}))
            code = result.returncode
            sys.exit(code if code >= 0 else 128 - code)
        case ["verify"]:
            verify(Path(".artifacts/cow"), int(os.environ["XDIST_WORKERS"]), EXPECTED)
            summarize(Path(".artifacts/cow"), os.environ["PREFORK"] == "true")
            result = report(Path(".artifacts/cow"))
            print(f"::notice title=Backend measurements::{result}")
            with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
                print(f"```json\n{result}\n```", file=summary)
        case _:
            raise SystemExit("expected select, run or verify")
