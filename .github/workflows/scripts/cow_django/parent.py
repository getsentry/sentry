"""Single-threaded preload process. Only the controller owns the peer socket."""

from __future__ import annotations

import os
import select
import signal
import socket
import sys
import time
from importlib import import_module
from pathlib import Path


def preload() -> None:
    if "DJANGO_SETTINGS_MODULE" in os.environ:
        raise RuntimeError("Django settings must be selected after worker identity")

    from django.apps import apps
    from django.conf import settings

    import_module("django.db.models")
    import_module("django.urls")
    if settings.configured or apps.ready or "sentry" in sys.modules:
        raise RuntimeError("unexpected application state during preload")
    identity = {"PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT", "PYTEST_XDIST_TESTRUNUID"}
    if identity & os.environ.keys():
        raise RuntimeError("worker identity already assigned")
    if len(os.listdir("/proc/self/task")) != 1:
        raise RuntimeError("preload parent must remain single threaded")


def serve(server: socket.socket) -> None:
    workers: dict[int, socket.socket] = {}
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    preload()
    if "cow_metrics" in os.environ.get("PYTEST_PLUGINS", "").split(","):
        Path(".artifacts/cow/preload.json").write_text(str(time.process_time()))
    server.sendall(b"R")
    try:
        while True:
            ready, _, _ = select.select([server, *workers.values()], [], [], 0.2)
            for pid, status in list(workers.items()):
                child, code = os.waitpid(pid, os.WNOHANG)
                if child:
                    with workers.pop(pid):
                        try:
                            status.sendall(f"{os.waitstatus_to_exitcode(code)}\n".encode())
                        except OSError:
                            pass
                elif status in ready:
                    try:
                        status.recv(1, socket.MSG_DONTWAIT)
                    except BlockingIOError:
                        continue
                    os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
                    workers.pop(pid).close()
            if server not in ready:
                continue
            request, fds, _, _ = socket.recv_fds(server, 1, 3)
            if not request:
                return
            stdin, stdout, control = fds
            pid = os.fork()
            if pid == 0:
                server.close()
                for status in workers.values():
                    status.close()
                workers.clear()
                os.close(control)
                os.dup2(stdin, 0)
                os.dup2(stdout, 1)
                os.close(stdin)
                os.close(stdout)
                signal.signal(signal.SIGINT, signal.default_int_handler)
                sys.argv = ["-c"]
                from execnet.gateway_io import popen_bootstrapline

                exec(popen_bootstrapline, {"__name__": "__main__"})
                return
            os.close(stdin)
            os.close(stdout)
            workers[pid] = socket.socket(fileno=control)
            server.sendall(b"W")
    finally:
        for pid, status in workers.items():
            status.close()
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as server:
        serve(server)
