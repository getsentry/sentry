#!/usr/bin/env python3
"""Opt-in Snuba probe. Use --start, --wait and finally --stop. COW_SNUBA_PRELOAD=0
loads the same dependencies after fork as a control.
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
base = importlib.import_module("bootstrap-snuba")
NAME = "snuba-cow"
LABEL = "sentry.ci.snuba-prefork=1"


def start_api(workers: range, image: str, network: str, preload: bool) -> None:
    ports = [1230 + i for i in workers]
    container = base.docker(
        "run",
        "-d",
        "--init",
        "--label",
        LABEL,
        "--name",
        NAME,
        "--network",
        network,
        *(arg for port in ports for arg in ("-p", f"127.0.0.1:{port}:{port}")),
        *base.ENV_ARGS,
        "-e",
        "DEBUG=1",
        "-e",
        f"COW_SNUBA_PRELOAD={int(preload)}",
        "--mount",
        f"type=bind,src={HERE / 'parent.py'},dst=/parent.py,readonly",
        "--entrypoint",
        "python3",
        image,
        "/parent.py",
        *(base.worker_db(i) for i in workers),
        check=True,
    ).stdout.strip()
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if base.docker_inspect(container, "{{.State.Running}}") != "true":
                break
            if all(base.http_ok(f"http://127.0.0.1:{port}/health") for port in ports):
                base.log(f"Snuba prefork APIs healthy on {ports}")
                return
            time.sleep(2)
        raise RuntimeError("Snuba prefork APIs failed health checks")
    except BaseException:
        try:
            logs = base.docker("logs", "--tail", "40", container)
            base.log(logs.stdout + logs.stderr)
        finally:
            result = base.docker("rm", "-f", container)
            if result.returncode:
                base.log(f"::error::Failed to remove {container}: {result.stderr}")
        raise


def stop_api() -> None:
    result = base.docker("ps", "-aq", "--filter", f"label={LABEL}", check=True)
    for container in result.stdout.splitlines():
        base.docker("rm", "-f", container, check=True)


def main() -> None:
    workers = range(int(os.environ["XDIST_WORKERS"]))
    if not 1 <= len(workers) <= 7:
        raise ValueError("XDIST_WORKERS must be between 1 and 7")
    preload = os.environ.get("COW_SNUBA_PRELOAD", "1")
    if preload not in ("0", "1"):
        raise ValueError("COW_SNUBA_PRELOAD must be 0 or 1")
    base.wait_for_prerequisites()
    _, network = base.inspect_snuba_container()
    image = base.docker_inspect("snuba-snuba-1", "{{.Image}}")
    if not image:
        raise RuntimeError("Cannot identify Snuba image")
    base.log(f"Snuba image {image}, COW_SNUBA_PRELOAD={preload}")
    base.configure_clickhouse()
    base.set_monitor_phase("snuba-bootstrap")
    bootstrap = partial(base.bootstrap_worker, image=image, network=network)
    try:
        bootstrap(0)
        if len(workers) > 1:
            base.copy_or_bootstrap(0, workers[1:], bootstrap)
    finally:
        base.set_monitor_phase("setup")
    base.wait_for_devservices()
    try:
        base.docker("stop", "snuba-snuba-1", timeout=30, check=True)
    except subprocess.TimeoutExpired:
        base.docker("kill", "snuba-snuba-1", check=True)
    start_api(workers, image, network, preload == "1")


if __name__ == "__main__":
    match sys.argv[1:]:
        case []:
            main()
        case ["--start"]:
            Path(base.EXIT_FILE).unlink(missing_ok=True)
            base.__file__ = __file__
            base.start_background()
        case ["--run-background"]:
            base.__file__ = __file__
            base.run_background()
        case ["--wait"]:
            base.wait_background()
        case ["--stop"]:
            stop_api()
        case ["--query-log"]:
            base.report_query_log()
        case _:
            base.fail(f"Unknown arguments: {sys.argv[1:]}")
