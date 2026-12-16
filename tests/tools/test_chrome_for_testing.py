from __future__ import annotations

import hashlib
import io
import os
import stat
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

import pytest

from tools import chrome_for_testing
from tools.chrome_for_testing import (
    ARTIFACTS,
    CHROME_BINARY,
    PLATFORMS,
    Artifact,
    Error,
    Pin,
    Platform,
    bump,
    host_platform,
    install,
    install_root,
    installed,
    load_pin,
    platform_for,
)

Builds = dict[tuple[Platform, Artifact], bytes]

VERSION = "156.0.8078.47"


def _zip(members: dict[str, tuple[int, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, (mode, data) in members.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            zf.writestr(info, data)
    return buf.getvalue()


def _build(platform: Platform, artifact: Artifact) -> bytes:
    top = f"{artifact}-{platform}"
    if artifact == "chromedriver":
        return _zip({f"{top}/chromedriver": (stat.S_IFREG | 0o755, b"driver")})
    return _zip(
        {
            CHROME_BINARY[platform]: (stat.S_IFREG | 0o755, b"chrome"),
            f"{top}/resources.pak": (stat.S_IFREG | 0o644, b"pak"),
            f"{top}/current": (stat.S_IFLNK | 0o777, b"resources.pak"),
        }
    )


def _serve(tmp_path: Path, version: str, builds: Builds) -> str:
    base = tmp_path / "downloads"
    for (platform, artifact), data in builds.items():
        path = base / version / platform / f"{artifact}-{platform}.zip"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return base.as_uri()


def _builds() -> Builds:
    return {(p, a): _build(p, a) for p in PLATFORMS for a in ARTIFACTS}


def _pin(version: str, builds: Builds) -> Pin:
    sha256 = {
        p: {a: hashlib.sha256(builds[p, a]).hexdigest() for a in ARTIFACTS} for p in PLATFORMS
    }
    return Pin(version, sha256)


def test_install_verifies_extracts_and_then_does_nothing(tmp_path: Path) -> None:
    builds = _builds()
    base_url = _serve(tmp_path, VERSION, builds)
    root = tmp_path / "install"

    paths = install(_pin(VERSION, builds), "linux64", root, base_url)

    assert paths.chrome == root / VERSION / "linux64/chrome-linux64/chrome"
    assert paths.chromedriver == root / VERSION / "linux64/chromedriver-linux64/chromedriver"
    assert os.access(paths.chrome, os.X_OK) and os.access(paths.chromedriver, os.X_OK)
    assert not os.access(paths.chrome.with_name("resources.pak"), os.X_OK)
    assert os.readlink(paths.chrome.with_name("current")) == "resources.pak"
    assert sorted(os.listdir(root)) == [VERSION]

    unreachable = (tmp_path / "nowhere").as_uri()
    assert install(_pin(VERSION, builds), "linux64", root, unreachable) == paths


def test_checksum_mismatch_leaves_nothing(tmp_path: Path) -> None:
    builds = _builds()
    base_url = _serve(tmp_path, VERSION, builds)
    pin = _pin(VERSION, {**builds, ("linux64", "chromedriver"): b"something else"})
    root = tmp_path / "install"

    with pytest.raises(Error, match="does not match the pinned"):
        install(pin, "linux64", root, base_url)

    assert os.listdir(root) == []


class _DropsMidStream:
    def __init__(self, data: bytes) -> None:
        self._chunks = [data[: len(data) // 2]]

    def __enter__(self) -> _DropsMidStream:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def read(self, size: int) -> bytes:
        if self._chunks:
            return self._chunks.pop()
        raise ConnectionResetError("connection reset by peer")


def test_partial_download_leaves_nothing(tmp_path: Path) -> None:
    builds = _builds()
    root = tmp_path / "install"

    with mock.patch.object(
        urllib.request,
        "urlopen",
        side_effect=lambda url, timeout: _DropsMidStream(builds["linux64", "chrome"]),
    ) as urlopen:
        with pytest.raises(Error, match="connection reset"):
            install(_pin(VERSION, builds), "linux64", root, "https://example.invalid")

    assert urlopen.call_count == chrome_for_testing.DOWNLOAD_ATTEMPTS
    assert os.listdir(root) == []


def test_download_without_the_binary_leaves_nothing(tmp_path: Path) -> None:
    builds = {**_builds(), ("linux64", "chromedriver"): _zip({"LICENSE": (0o644, b"")})}
    base_url = _serve(tmp_path, VERSION, builds)
    root = tmp_path / "install"

    with pytest.raises(Error, match="chromedriver-linux64/chromedriver is missing"):
        install(_pin(VERSION, builds), "linux64", root, base_url)

    assert os.listdir(root) == []


def test_unsafe_archive_member_is_rejected(tmp_path: Path) -> None:
    builds = {**_builds(), ("linux64", "chrome"): _zip({"../escape": (0o644, b"")})}
    base_url = _serve(tmp_path, VERSION, builds)
    root = tmp_path / "install"

    with pytest.raises(Error, match="unsafe member"):
        install(_pin(VERSION, builds), "linux64", root, base_url)

    assert not (tmp_path / "escape").exists()
    assert os.listdir(root) == []


def test_a_new_pin_keeps_the_old_build(tmp_path: Path) -> None:
    builds = _builds()
    root = tmp_path / "install"
    old = install(_pin(VERSION, builds), "linux64", root, _serve(tmp_path, VERSION, builds))

    new_version = "157.0.8100.1"
    new = install(_pin(new_version, builds), "linux64", root, _serve(tmp_path, new_version, builds))

    assert os.access(old.chromedriver, os.X_OK) and os.access(new.chromedriver, os.X_OK)
    assert sorted(os.listdir(root)) == [VERSION, new_version]


def test_losing_a_concurrent_install_keeps_the_winners_build(tmp_path: Path) -> None:
    builds = _builds()
    base_url = _serve(tmp_path, VERSION, builds)
    root = tmp_path / "install"
    pin = _pin(VERSION, builds)
    real_extract = chrome_for_testing.extract
    winner: list[chrome_for_testing.Install] = []
    raced = False

    def extract_after_another_install_wins(archive: Path, dest: Path) -> None:
        nonlocal raced
        if not raced:
            raced = True
            winner.append(install(pin, "linux64", root, base_url))
        real_extract(archive, dest)

    with mock.patch.object(chrome_for_testing, "extract", extract_after_another_install_wins):
        loser = install(pin, "linux64", root, base_url)

    assert loser == winner[0] == chrome_for_testing.binaries(root / VERSION / "linux64", "linux64")
    assert os.access(loser.chrome, os.X_OK) and os.access(loser.chromedriver, os.X_OK)
    assert os.listdir(root) == [VERSION]
    assert os.listdir(root / VERSION) == ["linux64"]


@pytest.mark.parametrize(
    ("xdg_cache_home", "expected"),
    [
        ("/xdg", "/xdg/sentry/chrome-for-testing"),
        (None, "/home/me/.cache/sentry/chrome-for-testing"),
        ("", "/home/me/.cache/sentry/chrome-for-testing"),
        ("relative", "/home/me/.cache/sentry/chrome-for-testing"),
    ],
)
def test_install_root(xdg_cache_home: str | None, expected: str) -> None:
    assert install_root(xdg_cache_home, Path("/home/me")) == Path(expected)


def test_bump_pins_the_sha256_of_each_download(tmp_path: Path) -> None:
    builds = _builds()
    base_url = _serve(tmp_path, VERSION, builds)
    pin_file = tmp_path / "chrome_for_testing.json"

    assert bump(VERSION, pin_file, base_url) == _pin(VERSION, builds)
    assert load_pin(pin_file) == _pin(VERSION, builds)


def test_bump_rejects_a_malformed_version(tmp_path: Path) -> None:
    with pytest.raises(Error, match="bad version"):
        bump("156/../..", tmp_path / "chrome_for_testing.json", (tmp_path / "x").as_uri())


def test_installed_requires_the_pinned_build(tmp_path: Path) -> None:
    builds = _builds()
    pin_file = tmp_path / "chrome_for_testing.json"
    bump(VERSION, pin_file, _serve(tmp_path, VERSION, builds))
    root = tmp_path / "install"

    with pytest.raises(Error, match=f"{VERSION} is not installed. Run `mise run setup`"):
        installed(root, pin_file)

    expected = install(load_pin(pin_file), host_platform(), root, (tmp_path / "downloads").as_uri())
    assert installed(root, pin_file) == expected


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("darwin", "arm64", "mac-arm64"),
        ("linux", "x86_64", "linux64"),
        ("linux", "aarch64", "linux-arm64"),
    ],
)
def test_platform_for(system: str, machine: str, expected: Platform) -> None:
    assert platform_for(system, machine) == expected


def test_intel_macs_have_no_pin() -> None:
    with pytest.raises(Error, match="not pinned for darwin x86_64"):
        platform_for("darwin", "x86_64")


def test_the_committed_pin_loads() -> None:
    load_pin()
