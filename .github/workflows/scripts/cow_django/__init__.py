"""Opt-in local xdist transport for Linux CI. PYTEST_DONT_REWRITE"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from contextlib import ExitStack

import pytest
from execnet import XSpec, gateway_io
from execnet.gateway_base import ExecModel, Popen2IO


class WorkerIO(Popen2IO):
    def __init__(self, server: socket.socket, execmodel: ExecModel) -> None:
        with ExitStack() as stack, ExitStack() as owned:
            stdin, writer = os.pipe()
            stack.callback(os.close, stdin)
            output = owned.enter_context(os.fdopen(writer, "wb"))
            reader, stdout = os.pipe()
            stack.callback(os.close, stdout)
            source = owned.enter_context(os.fdopen(reader, "rb"))
            self.status, peer = socket.socketpair()
            owned.enter_context(self.status)
            stack.enter_context(peer)
            super().__init__(output, source, execmodel)
            socket.send_fds(server, [b"W"], [stdin, stdout, peer.fileno()])
            if server.recv(1) != b"W":
                raise RuntimeError("cow_django worker launch failed")
            owned.pop_all()

    def wait(self) -> int:
        with self.status.makefile("rb") as stream:
            result = stream.readline()
        self.status.close()
        return int(result) if result else 1

    def kill(self) -> None:
        try:
            self.status.sendall(b"K")
        except OSError:
            pass


def pytest_configure(config: pytest.Config) -> None:
    if hasattr(config, "workerinput"):
        return
    if sys.platform != "linux":
        raise pytest.UsageError("cow_django requires Linux")
    if not config.getoption("numprocesses", default=None) or config.option.px:
        raise pytest.UsageError("cow_django requires local xdist -n workers without proxies")


@pytest.hookimpl(optionalhook=True, trylast=True)
def pytest_xdist_setupnodes(config: pytest.Config, specs: list[XSpec]) -> None:
    if any(str(spec) != "execmodel=main_thread_only//popen" for spec in specs):
        raise pytest.UsageError("cow_django supports plain local popen workers only")

    server, peer = socket.socketpair()
    with peer:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "cow_django.parent", str(peer.fileno())],
            pass_fds=(peer.fileno(),),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
        )

    def shutdown() -> None:
        server.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise
        if process.returncode:
            raise RuntimeError(f"cow_django parent exited with {process.returncode}")

    config.add_cleanup(shutdown)
    server.settimeout(30)
    if server.recv(1) != b"R":
        raise pytest.UsageError("cow_django preload failed")

    original = gateway_io.create_io

    def create_io(spec: XSpec, execmodel: ExecModel) -> Popen2IO:
        if any(spec is candidate for candidate in specs):
            return WorkerIO(server, execmodel)
        if spec.execmodel == "main_thread_only" and spec.id and spec.id.startswith("gw"):
            raise RuntimeError("unexpected xdist gateway outside cow_django worker specs")
        return original(spec, execmodel)

    patch = pytest.MonkeyPatch()
    patch.setattr(gateway_io, "create_io", create_io)
    config.add_cleanup(patch.undo)
