"""Record per-process milestones without changing collection or fixture results."""

from __future__ import annotations

import hashlib
import json
import os
import resource
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

OUTPUT = Path(".artifacts/cow")
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "controller")


def record(phase: str, **fields: Any) -> None:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    row = dict(
        phase=phase,
        monotonic_ns=time.monotonic_ns(),
        cpu_s=usage.ru_utime + usage.ru_stime,
        minor_faults=usage.ru_minflt,
        major_faults=usage.ru_majflt,
        **fields,
    )
    rollup = Path("/proc/self/smaps_rollup")
    if rollup.exists():
        for line in rollup.read_text().splitlines():
            name, _, value = line.partition(":")
            if name in {"Pss", "Private_Dirty"}:
                row[name.lower() + "_kib"] = int(value.split()[0])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with (OUTPUT / f"{WORKER}-{os.getpid()}.jsonl").open("a") as output:
        print(json.dumps(row), file=output)


@pytest.hookimpl(tryfirst=True)
def pytest_configure() -> None:
    record("configure")


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart() -> None:
    record("session")


@pytest.hookimpl(wrapper=True)
def pytest_collection() -> Generator[None, None, Any]:
    record("collection_start")
    return (yield)


def pytest_collection_finish(session: pytest.Session) -> None:
    nodes = [item.nodeid for item in session.items]
    digest = hashlib.sha256("".join(f"{node}\n" for node in sorted(nodes)).encode()).hexdigest()
    record("collected", count=len(nodes), sha256=digest)


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef: pytest.FixtureDef[Any]) -> Generator[None, None, Any]:
    if fixturedef.argname != "django_db_setup":
        return (yield)
    record("database_start")
    result = yield
    record("database_ready")
    return result


def pytest_sessionfinish(exitstatus: int) -> None:
    record("finish", exitstatus=exitstatus)
