"""Set up this repo with mise when a devenv without mise support syncs it.

devenv 1.40.0 and older run this file on `devenv sync` and `devenv fetch`.
Newer releases find mise.toml and run mise themselves, so they skip it.
Delete this directory when no one runs devenv 1.40.0 or older.

Adapted from https://github.com/getsentry/devenv/blob/main/examples/mise/devenv/sync.py
to pin mise by sha256, as getsentry/setup does.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
import urllib.request

MISE_VERSION = "2026.12.8"
# The raw binaries' lines in the release's SHASUMS256.txt.
MISE_SHA256 = {
    "macos-arm64": "1941b8ff0f17bbe138f724200fedfa9e58e4d91557f168c8e2f32060ff2fc66d",
    "linux-arm64": "75b611916d658173af128abce62c8b9ed1614e1e902d65b036098db0366f6b8b",
    "linux-x64": "c2857f0ac537563ddd883127d8f7f8278d9cce7bf3705559eb4bf19ff7116b1d",
}
MISE_PLATFORMS = {
    ("Darwin", "arm64"): "macos-arm64",
    ("Linux", "aarch64"): "linux-arm64",
    ("Linux", "arm64"): "linux-arm64",
    ("Linux", "x86_64"): "linux-x64",
}


def mise_platform() -> str:
    system, machine = platform.system(), platform.machine()
    try:
        return MISE_PLATFORMS[(system, machine)]
    except KeyError:
        raise SystemExit(f"mise {MISE_VERSION} is not pinned for {system} {machine}.") from None


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def install_mise(plat: str) -> str:
    # The same place a newer devenv installs mise, which is on PATH.
    prefix = os.path.expanduser("~/.local/share/sentry-devenv")
    bindir = f"{prefix}/bin"
    mise = f"{bindir}/mise"
    want = MISE_SHA256[plat]
    os.makedirs(bindir, exist_ok=True)
    if not os.path.isfile(mise) or sha256(mise) != want:
        print(f"Installing mise {MISE_VERSION} into {bindir}...")
        with tempfile.TemporaryDirectory(dir=bindir) as tmpd:
            download = f"{tmpd}/mise"
            urllib.request.urlretrieve(
                f"https://github.com/jdx/mise/releases/download/v{MISE_VERSION}/mise-v{MISE_VERSION}-{plat}",
                download,
            )
            got = sha256(download)
            if got != want:
                raise SystemExit(f"mise checksum mismatch: got {got}, want {want}")
            os.chmod(download, 0o755)
            os.replace(download, mise)
    # With this file under its install prefix, mise refuses `mise self-update`
    # and self_update.auto (https://mise.jdx.dev/packaging.html).
    os.makedirs(f"{prefix}/lib/mise", exist_ok=True)
    with open(f"{prefix}/lib/mise/mise-self-update-instructions.toml", "w") as f:
        f.write(
            f'message = "sentry pins mise {MISE_VERSION} by sha256. '
            'To change it, update MISE_VERSION and MISE_SHA256 in devenv/sync.py."\n'
        )
    return mise


def main(context: dict[str, str]) -> int:
    plat = mise_platform()
    found = find_mise()
    mise = found if found is not None and sha256(found) == MISE_SHA256[plat] else install_mise(plat)
    for args in (("install",), ("run", "setup")):
        rc = subprocess.call((mise, *args), cwd=context["reporoot"])
        if rc:
            return rc
    return 0
