from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import bootstrap
import parent
import pytest


@pytest.fixture(autouse=True)
def isolate_services(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("unmocked lifecycle operation")

    monkeypatch.setattr(bootstrap.base, "docker", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "bind", forbidden)
    monkeypatch.setattr(os, "fork", forbidden)
    monkeypatch.setattr(os, "kill", forbidden)


def test_incomplete_mock_fails_closed() -> None:
    with pytest.raises(AssertionError, match="unmocked"):
        bootstrap.stop_api()
    with pytest.raises(AssertionError, match="unmocked"):
        bootstrap.base.http_ok("http://127.0.0.1:1/health")


@pytest.mark.parametrize("preload", [True, False])
def test_bootstrap(preload: bool) -> None:
    with (
        patch.dict(os.environ, XDIST_WORKERS="2", COW_SNUBA_PRELOAD=str(int(preload))),
        patch.object(bootstrap, "base") as base,
    ):
        base.worker_db.side_effect = ["default_gw0", "default_gw1"]
        base.inspect_snuba_container.return_value = ("tag", "net")
        base.docker_inspect.side_effect = ["sha256:image", "true"]
        base.docker.return_value.stdout = "container"
        base.http_ok.return_value = True
        bootstrap.main()
        base.bootstrap_worker.assert_called_once_with(0, image="sha256:image", network="net")
        assert base.copy_or_bootstrap.call_args.args[:2] == (0, range(1, 2))
        args = base.docker.call_args.args
        assert args[-4:] == ("sha256:image", "/parent.py", "default_gw0", "default_gw1")
        assert f"COW_SNUBA_PRELOAD={int(preload)}" in args
        assert "127.0.0.1:1230:1230" in args
        assert "127.0.0.1:1231:1231" in args
        assert base.http_ok.call_args_list == [
            call("http://127.0.0.1:1230/health"),
            call("http://127.0.0.1:1231/health"),
        ]


def test_stop_only_removes_probe() -> None:
    with patch.object(bootstrap, "base") as base:
        base.docker.return_value.stdout = "container\n"
        bootstrap.stop_api()
        assert base.docker.call_args_list == [
            call("ps", "-aq", "--filter", "label=sentry.ci.snuba-prefork=1", check=True),
            call("rm", "-f", "container", check=True),
        ]


def test_failed_start_removes_container() -> None:
    with patch.object(bootstrap, "base") as base:
        base.docker.return_value.stdout = "container"
        base.docker_inspect.return_value = "false"
        with pytest.raises(RuntimeError, match="health checks"):
            bootstrap.start_api(range(2), "image", "net", True)
        base.docker.assert_called_with("rm", "-f", "container")


@pytest.mark.parametrize("workers", ["0", "8"])
def test_worker_bounds(workers: str) -> None:
    with patch.dict(os.environ, XDIST_WORKERS=workers), pytest.raises(ValueError, match="1 and 7"):
        bootstrap.main()


def test_worker_environment_precedes_settings() -> None:
    server = MagicMock()
    app = object()

    def load(name: str) -> object:
        assert os.environ["CLICKHOUSE_DATABASE"] == "default_gw2"
        assert os.environ["REDIS_DB"] == "3"
        return {
            "snuba.settings": SimpleNamespace(REDIS_DB=3, CLUSTERS=[{"database": "default_gw2"}]),
            "snuba.web.wsgi": SimpleNamespace(application=app),
            "werkzeug.serving": server,
        }[name]

    with patch.dict(os.environ), patch.object(parent.importlib, "import_module", load):
        parent.serve(2, "default_gw2")
    server.make_server.assert_called_once_with("0.0.0.0", 1232, app, threaded=True)


def test_refuse_inherited_state() -> None:
    with patch.dict(sys.modules, {"snuba.settings": MagicMock()}):
        with pytest.raises(RuntimeError, match="Snuba imported"):
            parent.check_parent()
    with patch.object(os, "listdir", return_value=["1", "2"]):
        with pytest.raises(RuntimeError, match="native thread"):
            parent.check_parent()
    with patch.object(os, "listdir", side_effect=[["1"], ["5"]]), patch.object(os, "fstat"):
        with pytest.raises(RuntimeError, match="descriptor 5"):
            parent.check_parent()


@pytest.mark.parametrize("preload", [True, False])
def test_import_order(preload: bool) -> None:
    events = MagicMock()
    events.fork.return_value = 0
    with (
        patch.object(parent, "gc"),
        patch.object(parent, "load_dependencies", events.load),
        patch.object(parent, "check_parent", events.check),
        patch.object(parent.os, "fork", events.fork),
        patch.object(parent, "serve", events.serve),
    ):
        parent.main(["default_gw0"], preload)
    expected = [call.check(), call.fork()]
    expected.insert(0 if preload else 2, call.load())
    assert events.mock_calls == [*expected, call.serve(0, "default_gw0")]


def test_child_exit_aborts_and_reaps_sibling() -> None:
    with (
        patch.object(parent, "gc"),
        patch.object(parent, "check_parent"),
        patch.object(parent, "os") as processes,
    ):
        processes.fork.side_effect = [101, 102]
        processes.wait.return_value = (102, 0)
        with pytest.raises(RuntimeError, match="child 102 exited"):
            parent.main(["default_gw0", "default_gw1"], False)
        processes.kill.assert_called_once_with(101, signal.SIGKILL)
        processes.waitpid.assert_called_once_with(101, 0)
