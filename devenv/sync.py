"""Set up this repo with mise when a devenv without mise support syncs it.

devenv 1.40.0 and older run this file on `devenv sync` and `devenv fetch`.
Newer releases find mise.toml and run mise themselves, so they skip it.
Delete this directory when no one runs devenv 1.40.0 or older.

Based on https://github.com/getsentry/devenv/blob/main/examples/mise/devenv/sync.py,
with mise pinned to one release by sha256.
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
# The raw mise-v<version>-<platform> binaries in the release's SHASUMS256.txt.
MISE_SHA256 = {
    "macos-arm64": "1941b8ff0f17bbe138f724200fedfa9e58e4d91557f168c8e2f32060ff2fc66d",
    "linux-arm64": "75b611916d658173af128abce62c8b9ed1614e1e902d65b036098db0366f6b8b",
    "linux-x64": "c2857f0ac537563ddd883127d8f7f8278d9cce7bf3705559eb4bf19ff7116b1d",
}


def mise_platform() -> str:
    system = {"Darwin": "macos", "Linux": "linux"}.get(platform.system())
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64"}.get(platform.machine())
    name = f"{system}-{arch}"
    if name not in MISE_SHA256:
        raise SystemExit(
            f"No pinned mise for {platform.system()} {platform.machine()}. "
            f"Install mise {MISE_VERSION} yourself: https://mise.jdx.dev/installing-mise.html"
        )
    return name


def sha256(path: str) -> str | None:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
    except FileNotFoundError:
        return None
    return digest.hexdigest()


def find_mise(want: str) -> str | None:
    home = os.path.expanduser("~")
    for path in (
        *os.get_exec_path(),
        f"{home}/.local/bin",
        f"{home}/.local/share/sentry-devenv/bin",
    ):
        binary = shutil.which("mise", path=path or os.curdir)
        if binary is not None and sha256(binary) == want:
            return os.path.abspath(binary)
    return None


def install_mise(name: str, want: str) -> str:
    # The same place a newer devenv installs mise, which is on PATH.
    bindir = os.path.expanduser("~/.local/share/sentry-devenv/bin")
    mise = f"{bindir}/mise"
    os.makedirs(bindir, exist_ok=True)
    print(f"Installing mise {MISE_VERSION} into {bindir}...")
    url = (
        f"https://github.com/jdx/mise/releases/download/v{MISE_VERSION}/mise-v{MISE_VERSION}-{name}"
    )
    with tempfile.TemporaryDirectory(dir=bindir) as tmpd:
        download = f"{tmpd}/mise"
        urllib.request.urlretrieve(url, download)
        got = sha256(download)
        if got != want:
            raise SystemExit(f"mise checksum mismatch: got {got}, want {want}")
        os.chmod(download, 0o755)
        os.replace(download, mise)
    # With this file under its install prefix, two levels above the binary, mise
    # refuses `mise self-update` and self_update.auto (https://mise.jdx.dev/packaging.html).
    lib = f"{os.path.dirname(bindir)}/lib/mise"
    os.makedirs(lib, exist_ok=True)
    with open(f"{lib}/mise-self-update-instructions.toml", "w") as f:
        f.write(
            f'message = "devenv/sync.py pins mise {MISE_VERSION} by sha256. '
            'To change it, update MISE_VERSION and MISE_SHA256 there and rerun devenv sync."\n'
        )
    return mise


def main(context: dict[str, str]) -> int:
    name = mise_platform()
    want = MISE_SHA256[name]
    mise = find_mise(want) or install_mise(name, want)
    for args in (("install",), ("run", "setup")):
        rc = subprocess.call((mise, *args), cwd=context["reporoot"])
        if rc:
            return rc
    return 0
