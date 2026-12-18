from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import IO

import pytest

from sentry.anomaly_detection.integration_tests.bucket import PREFIX, downloaded_cases


@dataclass
class FakeBlob:
    name: str
    data: bytes = b""
    fails: bool = False

    def download_to_file(self, file_obj: IO[bytes]) -> None:
        if self.fails:
            raise ConnectionError("download failed")
        file_obj.write(self.data)


def test_mirrors_the_bucket_layout(tmp_path: Path) -> None:
    dest = tmp_path / "cases"
    blobs = [
        FakeBlob(PREFIX),
        FakeBlob(f"{PREFIX}captures/"),
        FakeBlob(f"{PREFIX}captures/v1/inc-1.capture", b"capture"),
        FakeBlob(f"{PREFIX}labels/v1/inc-1.toml", b"labels"),
    ]

    with downloaded_cases(blobs, dest) as cases:
        assert cases == dest
        files = {
            path.relative_to(dest).as_posix(): path.read_bytes()
            for path in dest.rglob("*")
            if path.is_file()
        }

    assert files == {"captures/v1/inc-1.capture": b"capture", "labels/v1/inc-1.toml": b"labels"}


def test_deletes_the_cases_after_use(tmp_path: Path) -> None:
    dest = tmp_path / "cases"

    with downloaded_cases([FakeBlob(f"{PREFIX}captures/v1/inc-1.capture", b"capture")], dest):
        assert dest.is_dir()

    assert not dest.exists()


def test_deletes_the_cases_when_a_test_fails(tmp_path: Path) -> None:
    dest = tmp_path / "cases"

    with pytest.raises(AssertionError):
        with downloaded_cases([FakeBlob(f"{PREFIX}captures/v1/inc-1.capture", b"capture")], dest):
            raise AssertionError

    assert not dest.exists()


def test_deletes_a_partial_download(tmp_path: Path) -> None:
    dest = tmp_path / "cases"
    blobs = [
        FakeBlob(f"{PREFIX}captures/v1/inc-1.capture", b"capture"),
        FakeBlob(f"{PREFIX}captures/v1/inc-2.capture", fails=True),
    ]

    with pytest.raises(ConnectionError):
        with downloaded_cases(blobs, dest):
            pass

    assert not dest.exists()
