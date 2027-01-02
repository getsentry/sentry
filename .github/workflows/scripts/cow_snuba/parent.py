#!/usr/bin/env python3
"""Run in the Linux Snuba image. Bind each child to its databases before importing Snuba."""

from __future__ import annotations

import errno
import gc
import importlib
import os
import signal
import sys


def check_parent() -> None:
    if any(name.partition(".")[0] == "snuba" for name in sys.modules):
        raise RuntimeError("Snuba imported before fork")
    if len(os.listdir("/proc/self/task")) != 1:
        raise RuntimeError("Prefork parent must have exactly one native thread")
    for fd in os.listdir("/proc/self/fd"):
        if int(fd) > 2:
            try:
                os.fstat(int(fd))
            except OSError as error:
                if error.errno == errno.EBADF:
                    continue
                raise
            raise RuntimeError(f"Unexpected open descriptor {fd} before fork")


def serve(worker: int, database: str) -> None:
    os.environ.update(CLICKHOUSE_DATABASE=database, REDIS_DB=str(worker + 1))
    settings = importlib.import_module("snuba.settings")
    if settings.REDIS_DB != worker + 1 or {c["database"] for c in settings.CLUSTERS} != {database}:
        raise RuntimeError(f"Incorrect database settings for gw{worker}")
    application = importlib.import_module("snuba.web.wsgi").application
    serving = importlib.import_module("werkzeug.serving")
    with serving.make_server("0.0.0.0", 1230 + worker, application, threaded=True) as server:
        server.serve_forever()


def load_dependencies() -> None:
    for module in ("flask", "jsonschema", "yaml", "simplejson"):
        importlib.import_module(module)


def main(databases: list[str], preload: bool) -> None:
    gc.disable()
    if preload:
        load_dependencies()
    gc.freeze()
    children: set[int] = set()
    try:
        for worker, database in enumerate(databases):
            check_parent()
            pid = os.fork()
            if pid == 0:
                children.clear()
                gc.enable()
                if not preload:
                    load_dependencies()
                serve(worker, database)
                return
            children.add(pid)
        pid, status = os.wait()
        children.remove(pid)
        raise RuntimeError(f"Snuba child {pid} exited with {os.waitstatus_to_exitcode(status)}")
    finally:
        for pid in children:
            os.kill(pid, signal.SIGKILL)
        for pid in children:
            os.waitpid(pid, 0)


if __name__ == "__main__":
    main(sys.argv[1:], bool(int(os.environ["COW_SNUBA_PRELOAD"])))
