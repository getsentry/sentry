"""Record per-process milestones without changing collection or fixture results."""

from __future__ import annotations

import hashlib
import json
import os
import resource
import sys
import time
from collections.abc import Generator
from contextlib import ExitStack
from pathlib import Path
from types import CodeType
from typing import Any

import pytest

OUTPUT = Path(".artifacts/cow")
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "controller")
CALL_CPU = pytest.StashKey[float]()
SETUP = pytest.StashKey[ExitStack]()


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


def trace_setup(stack: ExitStack, targets: dict[CodeType, str]) -> None:
    monitor = sys.monitoring
    tool = monitor.PROFILER_ID
    monitor.use_tool_id(tool, "cow_metrics")
    stack.callback(monitor.free_tool_id, tool)

    def enter(code: CodeType, offset: int) -> None:
        record(targets[code] + "_start")

    def leave(code: CodeType, offset: int, result: object) -> None:
        record(targets[code] + "_end")

    monitor.register_callback(tool, monitor.events.PY_START, enter)
    stack.callback(monitor.register_callback, tool, monitor.events.PY_START, None)
    monitor.register_callback(tool, monitor.events.PY_RETURN, leave)
    stack.callback(monitor.register_callback, tool, monitor.events.PY_RETURN, None)
    for code in targets:
        monitor.set_local_events(tool, code, monitor.events.PY_START | monitor.events.PY_RETURN)
        stack.callback(monitor.set_local_events, tool, code, 0)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    record("configure")
    import django

    sentry = sys.modules["sentry.testutils.pytest.sentry"]
    stack = config.stash[SETUP] = ExitStack()
    config.add_cleanup(stack.close)
    targets = {sentry.pytest_configure.__code__: "sentry", django.setup.__code__: "django"}
    trace_setup(stack, targets)
    config.stash[CALL_CPU] = 0.0


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    session.config.stash[SETUP].close()
    record("session")


@pytest.hookimpl(wrapper=True)
def pytest_collection() -> Generator[None, None, Any]:
    before = set(sys.modules)
    record("collection_start")
    result = yield
    record("collection_end", imports=sorted(set(sys.modules) - before))
    return result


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


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, None, Any]:
    start = time.process_time()
    try:
        return (yield)
    finally:
        item.config.stash[CALL_CPU] += time.process_time() - start


@pytest.hookimpl(wrapper=True)
def pytest_runtestloop() -> Generator[None, None, Any]:
    record("execution_start")
    result = yield
    record("execution_end")
    return result


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    record("finish", exitstatus=exitstatus, call_s=session.config.stash[CALL_CPU])
