"""Check that a container in colima's Docker can open a TCP connection to the host.

Ported from getsentry/devenv's docker.check_docker_to_host_connectivity, which
devenv's colima start ran. setup:colima restarts colima when this fails.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import threading

DOCKER_CONTEXT = "colima"
IMAGE = "busybox:1.36.1-musl"
NC_TIMEOUT_SECONDS = 3
ACCEPT_POLL_SECONDS = 0.2


def _accept_until(server: socket.socket, done: threading.Event) -> None:
    while not done.is_set():
        try:
            conn, _ = server.accept()
        except TimeoutError:
            continue
        conn.close()


def container_reaches_host() -> bool:
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(ACCEPT_POLL_SECONDS)
        port = server.getsockname()[1]
        done = threading.Event()
        listener = threading.Thread(target=_accept_until, args=(server, done))
        listener.start()
        try:
            returncode = subprocess.call(
                (
                    "docker",
                    # Pinned so the result doesn't depend on the current context.
                    f"--context={DOCKER_CONTEXT}",
                    "run",
                    "--rm",
                    "--add-host=host.docker.internal:host-gateway",
                    IMAGE,
                    "/bin/sh",
                    "-c",
                    f"/bin/echo hi | /bin/nc -w {NC_TIMEOUT_SECONDS} host.docker.internal {port}",
                )
            )
        finally:
            done.set()
            listener.join()
    return returncode == 0


def main() -> int:
    if container_reaches_host():
        return 0
    print(f"a container in Docker context {DOCKER_CONTEXT} can't reach the host", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
