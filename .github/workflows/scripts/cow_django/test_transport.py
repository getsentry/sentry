from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


def run_pytest(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env.pop("DJANGO_SETTINGS_MODULE", None)
    (directory / "pytest.ini").write_text("[pytest]\n")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "xdist.plugin", "-p", "cow_django", *args],
        cwd=directory,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_reject_unsupported(tmp_path: Path) -> None:
    result = run_pytest(tmp_path, "-n0")
    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "cow_django requires" in result.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux procfs")
def test_shared_parent(tmp_path: Path) -> None:
    (tmp_path / "test_sample.py").write_text(
        """
import os
import sys
from pathlib import Path

assert "django.db.models" in sys.modules
from django.conf import settings
assert not settings.configured

def test_identity(worker_id):
    assert os.environ["PYTEST_XDIST_WORKER"] == worker_id
    settings.configure(SECRET_KEY=worker_id)
    assert settings.SECRET_KEY == worker_id
    Path(worker_id).write_text(f"{os.getppid()} {os.getpid()}")
"""
    )
    result = run_pytest(tmp_path, "-n2", "--dist=each")
    assert result.returncode == 0, result.stdout + result.stderr
    parent, first = (tmp_path / "gw0").read_text().split()
    other, second = (tmp_path / "gw1").read_text().split()
    assert parent == other
    assert first != second
    for pid in (parent, first, second):
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), 0)


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux procfs")
def test_restart_after_worker_exit(tmp_path: Path) -> None:
    (tmp_path / "test_crash.py").write_text(
        """
import os
from pathlib import Path

def test_crash(worker_id):
    Path(worker_id).write_text(str(os.getppid()))
    os._exit(17)

def test_replacement(worker_id):
    Path(worker_id).write_text(str(os.getppid()))
"""
    )
    result = run_pytest(tmp_path, "-n1", "--max-worker-restart=1")
    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert "1 failed, 1 passed" in result.stdout
    assert (tmp_path / "gw0").read_text() == (tmp_path / "gw1").read_text()
