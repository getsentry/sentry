from __future__ import annotations

import os
import sys
import time
from collections.abc import Generator
from pathlib import Path
from unittest import mock

import pytest

from tools import docker_host_connectivity

CONNECTING_DOCKER = """\
import socket, sys
port = int(sys.argv[-1].rsplit(" ", 1)[1])
with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
    conn.sendall(b"hi\\n")
    conn.settimeout(5)
    try:
        received = conn.recv(1)
    except ConnectionResetError:
        received = b""
    sys.exit(0 if received == b"" else 1)
"""

FAILING_DOCKER = "import sys; sys.exit(125)\n"


@pytest.fixture
def on_path(tmp_path: Path) -> Generator[Path]:
    with mock.patch.dict(os.environ, {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}):
        yield tmp_path


def _fake_docker(tmp_path: Path, source: str) -> Path:
    log = tmp_path / "argv"
    script = tmp_path / "docker"
    script.write_text(
        f"#!{sys.executable}\n"
        f"import sys; open({str(log)!r}, 'w').write('\\0'.join(sys.argv[1:]))\n" + source
    )
    script.chmod(0o755)
    return log


def test_container_reaches_host(on_path: Path) -> None:
    log = _fake_docker(on_path, CONNECTING_DOCKER)

    assert docker_host_connectivity.container_reaches_host()
    argv = log.read_text().split("\0")
    assert argv[:5] == [
        "--context=colima",
        "run",
        "--rm",
        "--add-host=host.docker.internal:host-gateway",
        "busybox:1.36.1-musl",
    ]


def test_container_cannot_reach_host(on_path: Path) -> None:
    _fake_docker(on_path, FAILING_DOCKER)

    start = time.monotonic()
    assert not docker_host_connectivity.container_reaches_host()
    assert time.monotonic() - start < 5
    assert docker_host_connectivity.main() == 1
