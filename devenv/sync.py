"""Set up this repo with mise when a devenv without mise support syncs it.

devenv 1.40.0 and older run this file on `devenv sync` and `devenv fetch`.
Newer releases find mise.toml and run mise themselves, so they skip it.
Delete this directory when no one runs devenv 1.40.0 or older.

Source: https://github.com/getsentry/devenv/blob/main/examples/mise/devenv/sync.py
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
import urllib.request

# The same pin as devenv/lib/mise.py in getsentry/devenv: the version and the
# sha256 of each raw binary from the release's SHASUMS256.txt.
VERSION = "2026.12.8"
ASSETS = {
    ("Darwin", "arm64"): (
        "macos-arm64",
        "1941b8ff0f17bbe138f724200fedfa9e58e4d91557f168c8e2f32060ff2fc66d",
    ),
    ("Darwin", "x86_64"): (
        "macos-x64",
        "9df7cbba3e5ff56192997bcd6427f8e79fef4bcdda03d2ef61898dc36980dd73",
    ),
    ("Linux", "aarch64"): (
        "linux-arm64",
        "75b611916d658173af128abce62c8b9ed1614e1e902d65b036098db0366f6b8b",
    ),
    ("Linux", "x86_64"): (
        "linux-x64",
        "c2857f0ac537563ddd883127d8f7f8278d9cce7bf3705559eb4bf19ff7116b1d",
    ),
}
# The same place a newer devenv installs mise, which is on PATH.
DEVENV_ROOT = os.path.expanduser("~/.local/share/sentry-devenv")


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_mise(want: str) -> str | None:
    # Only the pinned mise counts, not another version or a self-updated one.
    for path in (
        *os.get_exec_path(),
        os.path.expanduser("~/.local/bin"),
        f"{DEVENV_ROOT}/bin",
    ):
        binary = shutil.which("mise", path=path or os.curdir)
        if binary is not None and sha256(binary) == want:
            return os.path.abspath(binary)
    return None


def install_mise(target: str, want: str) -> str:
    bindir = f"{DEVENV_ROOT}/bin"
    os.makedirs(bindir, exist_ok=True)
    print(f"Installing mise {VERSION} into {bindir}...")
    release = f"https://github.com/jdx/mise/releases/download/v{VERSION}"
    url = f"{release}/mise-v{VERSION}-{target}"
    with tempfile.TemporaryDirectory(dir=bindir) as tmpd:
        staged = f"{tmpd}/mise"
        urllib.request.urlretrieve(url, staged)
        got = sha256(staged)
        if got != want:
            raise SystemExit(
                f"mise checksum mismatch for {url}: got {got}, want {want}",
            )
        os.chmod(staged, 0o755)
        os.replace(staged, f"{bindir}/mise")
    return f"{bindir}/mise"


def disable_self_update() -> None:
    # mise refuses `mise self-update` when this file is under its install
    # prefix, two levels above the binary (https://mise.jdx.dev/packaging.html).
    lib = f"{DEVENV_ROOT}/lib/mise"
    os.makedirs(lib, exist_ok=True)
    with open(f"{lib}/mise-self-update-instructions.toml", "w") as f:
        f.write(
            f'message = "devenv pins mise {VERSION} by sha256. To change it, '
            'update devenv/lib/mise.py in getsentry/devenv."\n'
        )


def main(context: dict[str, str]) -> int:
    asset = ASSETS.get((platform.system(), platform.machine()))
    if asset is None:
        raise SystemExit(
            f"No pinned mise for {platform.system()} {platform.machine()}. "
            "Upgrade devenv: https://github.com/getsentry/devenv"
        )
    target, want = asset
    mise = find_mise(want)
    if mise is None:
        mise = install_mise(target, want)
    if mise == f"{DEVENV_ROOT}/bin/mise":
        disable_self_update()
    for args in (("install",), ("run", "setup")):
        rc = subprocess.call((mise, *args), cwd=context["reporoot"])
        if rc:
            return rc
    return 0
