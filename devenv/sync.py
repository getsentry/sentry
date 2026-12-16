"""Set up this repo with mise when a devenv without mise support syncs it.

devenv 1.40.0 and older run this file on `devenv sync` and `devenv fetch`.
Newer releases find mise.toml and run mise themselves, so they skip it.
Delete this directory when no one runs devenv 1.40.0 or older.

Source: https://github.com/getsentry/devenv/blob/main/examples/mise/devenv/sync.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import urllib.request

INSTALLER = "https://github.com/jdx/mise/releases/latest/download/install.sh"


def find_mise() -> str | None:
    home = os.path.expanduser("~")
    for path in (
        *os.get_exec_path(),
        f"{home}/.local/bin",
        f"{home}/.local/share/sentry-devenv/bin",
    ):
        binary = shutil.which("mise", path=path or os.curdir)
        if binary is not None:
            return os.path.abspath(binary)
    return None


def install_mise() -> str:
    # The same place a newer devenv installs mise, which is on PATH.
    bindir = os.path.expanduser("~/.local/share/sentry-devenv/bin")
    os.makedirs(bindir, exist_ok=True)
    print(f"Installing the latest mise into {bindir}...")
    with tempfile.TemporaryDirectory(dir=bindir) as tmpd:
        installer = f"{tmpd}/install.sh"
        urllib.request.urlretrieve(INSTALLER, installer)
        env = {
            **os.environ,
            "MISE_INSTALL_PATH": f"{tmpd}/mise",
            "MISE_INSTALL_HELP": "0",
            "TMPDIR": tmpd,
        }
        if subprocess.call(("/bin/sh", installer), env=env):
            raise SystemExit(
                "Installing mise failed. Install it yourself: "
                "https://mise.jdx.dev/installing-mise.html"
            )
        os.replace(f"{tmpd}/mise", f"{bindir}/mise")
    return f"{bindir}/mise"


def main(context: dict[str, str]) -> int:
    mise = find_mise() or install_mise()
    for args in (("install",), ("run", "setup")):
        rc = subprocess.call((mise, *args), cwd=context["reporoot"])
        if rc:
            return rc
    return 0
