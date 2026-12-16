"""Installs the pinned Chrome for Testing build and its chromedriver.

Selenium tests run this build, never a system Chrome. The pin and the sha256
of each download live in chrome_for_testing.json.

Builds live in ${XDG_CACHE_HOME:-~/.cache}/sentry/chrome-for-testing/<version>/<platform>
and every checkout and worktree shares them. Nothing deletes old versions,
because another checkout may still pin one. To reclaim the space, delete the
<version> directories that no checkout pins, and any .tmp-* directory that a
killed install left behind.

    python3 tools/chrome_for_testing.py install
        Download, verify, and extract the pinned build for this machine. Does
        nothing when it is already there.
    python3 tools/chrome_for_testing.py path {chrome,chromedriver}
        Print the path of the installed binary.
    python3 tools/chrome_for_testing.py bump [VERSION]
        Pin VERSION, or the current Stable release, and record the sha256 of
        each of its downloads.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform as _platform
import re
import shutil
import signal
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Literal, NamedTuple

Platform = Literal["mac-arm64", "linux64", "linux-arm64"]
Artifact = Literal["chrome", "chromedriver"]

PLATFORMS: tuple[Platform, ...] = ("mac-arm64", "linux64", "linux-arm64")
ARTIFACTS: tuple[Artifact, ...] = ("chrome", "chromedriver")

PIN_FILE = Path(__file__).with_name("chrome_for_testing.json")
DOWNLOADS_URL = "https://storage.googleapis.com/chrome-for-testing-public"
CHANNELS_URL = "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions.json"
VERSION_RE = re.compile(r"\d+\.\d+\.\d+\.\d+")
DOWNLOAD_ATTEMPTS = 3
SOCKET_TIMEOUT_SECONDS = 60

CHROME_BINARY: Mapping[Platform, str] = {
    "mac-arm64": "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
    "linux64": "chrome-linux64/chrome",
    "linux-arm64": "chrome-linux-arm64/chrome",
}


class Error(Exception):
    pass


def install_root(xdg_cache_home: str | None, home: Path) -> Path:
    # The XDG Base Directory spec says to ignore an unset, empty, or relative
    # XDG_CACHE_HOME.
    if xdg_cache_home and os.path.isabs(xdg_cache_home):
        cache = Path(xdg_cache_home)
    else:
        cache = home / ".cache"
    return cache / "sentry" / "chrome-for-testing"


INSTALL_ROOT = install_root(os.environ.get("XDG_CACHE_HOME"), Path.home())


class Pin(NamedTuple):
    version: str
    sha256: Mapping[Platform, Mapping[Artifact, str]]


class Install(NamedTuple):
    chrome: Path
    chromedriver: Path


def platform_for(system: str, machine: str) -> Platform:
    if system == "darwin" and machine == "arm64":
        return "mac-arm64"
    if system == "linux" and machine == "x86_64":
        return "linux64"
    if system == "linux" and machine in ("aarch64", "arm64"):
        return "linux-arm64"
    raise Error(f"Chrome for Testing is not pinned for {system} {machine}")


def host_platform() -> Platform:
    return platform_for(sys.platform, _platform.machine())


def load_pin(path: Path = PIN_FILE) -> Pin:
    data = json.loads(path.read_text())
    version = data["version"]
    if not VERSION_RE.fullmatch(version):
        raise Error(f"{path}: bad version {version!r}")
    sha256 = {p: {a: data["sha256"][p][a] for a in ARTIFACTS} for p in PLATFORMS}
    return Pin(version, sha256)


def artifact_url(base_url: str, version: str, platform: Platform, artifact: Artifact) -> str:
    return f"{base_url}/{version}/{platform}/{artifact}-{platform}.zip"


def binaries(build: Path, platform: Platform) -> Install:
    return Install(
        chrome=build / CHROME_BINARY[platform],
        chromedriver=build / f"chromedriver-{platform}" / "chromedriver",
    )


def installed(root: Path = INSTALL_ROOT, pin_file: Path = PIN_FILE) -> Install:
    pin = load_pin(pin_file)
    platform = host_platform()
    paths = binaries(root / pin.version / platform, platform)
    if not (os.access(paths.chrome, os.X_OK) and os.access(paths.chromedriver, os.X_OK)):
        raise Error(
            f"Chrome for Testing {pin.version} is not installed. "
            f"Run `mise run setup` or `python3 tools/chrome_for_testing.py install`."
        )
    return paths


def download(url: str, dest: Path) -> str:
    """Writes url to dest and returns the sha256 of what it wrote."""
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        digest = hashlib.sha256()
        try:
            with (
                urllib.request.urlopen(url, timeout=SOCKET_TIMEOUT_SECONDS) as response,
                dest.open("wb") as f,
            ):
                while chunk := response.read(1 << 20):
                    digest.update(chunk)
                    f.write(chunk)
            return digest.hexdigest()
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == DOWNLOAD_ATTEMPTS:
                raise Error(f"{url}: HTTP {e.code}") from e
        except OSError as e:
            if attempt == DOWNLOAD_ATTEMPTS:
                raise Error(f"{url}: {e}") from e
    raise AssertionError("unreachable")


def extract(archive: Path, dest: Path) -> None:
    """Extracts archive into dest, keeping symlinks and file modes.

    zipfile.extractall drops both, which breaks the macOS app bundle and
    leaves the binaries without their executable bit.
    """
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = PurePosixPath(info.filename)
            if name.is_absolute() or ".." in name.parts:
                raise Error(f"{archive.name}: unsafe member {info.filename!r}")
            target = dest.joinpath(*name.parts)
            mode = info.external_attr >> 16
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                os.symlink(zf.read(info).decode(), target)
                continue
            with zf.open(info) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
            if stat.S_IMODE(mode):
                target.chmod(stat.S_IMODE(mode))


def install(pin: Pin, platform: Platform, root: Path, base_url: str = DOWNLOADS_URL) -> Install:
    """Installs the pinned build into root/<version>/<platform>.

    The build is staged in a temporary directory under root and renamed into
    place only after both downloads match their sha256 and both binaries are
    executable, so a failed or interrupted install leaves no partial build.
    Checkouts share root, so installs can race. A complete build only ever
    appears by that rename, so the loser keeps the winner's build.
    """
    dest = root / pin.version / platform
    if dest.is_dir():
        return binaries(dest, platform)

    print(f"⏳ Chrome for Testing {pin.version} ({platform})", flush=True)
    root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".tmp-", dir=root))
    try:
        stage = tmp / "stage"
        for artifact in ARTIFACTS:
            archive = tmp / f"{artifact}.zip"
            url = artifact_url(base_url, pin.version, platform, artifact)
            actual = download(url, archive)
            expected = pin.sha256[platform][artifact]
            if actual != expected:
                raise Error(f"{url}: sha256 {actual} does not match the pinned {expected}")
            extract(archive, stage)
            archive.unlink()
        for binary in binaries(stage, platform):
            if not os.access(binary, os.X_OK):
                raise Error(f"{binary.relative_to(stage)} is missing from the download")
        dest.parent.mkdir(exist_ok=True)
        try:
            stage.rename(dest)
        except OSError:
            # A concurrent install that finished first is just as good.
            if not dest.is_dir():
                raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"✅ Chrome for Testing {pin.version} ({platform})", flush=True)
    return binaries(dest, platform)


def stable_version(channels_url: str = CHANNELS_URL) -> str:
    with urllib.request.urlopen(channels_url, timeout=SOCKET_TIMEOUT_SECONDS) as response:
        return json.load(response)["channels"]["Stable"]["version"]


def bump(version: str, pin_file: Path = PIN_FILE, base_url: str = DOWNLOADS_URL) -> Pin:
    if not VERSION_RE.fullmatch(version):
        raise Error(f"bad version {version!r}")
    sha256: dict[Platform, dict[Artifact, str]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for platform in PLATFORMS:
            for artifact in ARTIFACTS:
                url = artifact_url(base_url, version, platform, artifact)
                print(f"⏳ {url}", flush=True)
                archive = Path(tmp) / "download.zip"
                sha256.setdefault(platform, {})[artifact] = download(url, archive)
                archive.unlink()

    pin = Pin(version, sha256)
    tmp_pin = pin_file.with_name(f".{pin_file.name}.tmp")
    tmp_pin.write_text(json.dumps(pin._asdict(), indent=2, sort_keys=True) + "\n")
    tmp_pin.replace(pin_file)
    return pin


def _terminate(signum: int, frame: object) -> None:
    # Raising here runs the cleanup in install() on SIGTERM too.
    raise SystemExit(128 + signum)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install")
    path = commands.add_parser("path")
    path.add_argument("binary", choices=("chrome", "chromedriver"))
    bump_parser = commands.add_parser("bump")
    bump_parser.add_argument("version", nargs="?")
    args = parser.parse_args(argv)

    signal.signal(signal.SIGTERM, _terminate)
    try:
        if args.command == "install":
            install(load_pin(), host_platform(), INSTALL_ROOT)
        elif args.command == "path":
            print(getattr(installed(), args.binary))
        else:
            pin = bump(args.version or stable_version())
            print(f"✅ pinned Chrome for Testing {pin.version} in {PIN_FILE}")
    except Error as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
