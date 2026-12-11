"""Helpers shared by the migrations of legacy File-backed payloads to Objectstore."""

from __future__ import annotations

import hashlib
import random
import tempfile
from typing import IO, TYPE_CHECKING

from objectstore_client import GetResponse, Session

from sentry.utils.retries import ConditionalRetryPolicy, exponential_delay

if TYPE_CHECKING:
    from sentry.models.files.file import File

_CHUNK_SIZE = 1024 * 1024


class ObjectstoreIntegrityError(Exception):
    """Objectstore payload checksum/size did not match the legacy File."""


class FilestoreIntegrityError(Exception):
    """Downloaded filestore payload did not match the File record."""

    def __init__(
        self,
        *,
        checksum: str,
        expected_checksum: str | None,
        size: int,
        expected_size: int | None,
    ) -> None:
        self.checksum = checksum
        self.expected_checksum = expected_checksum
        self.size = size
        self.expected_size = expected_size
        super().__init__(
            f"Filestore payload does not match File record "
            f"(checksum={checksum!r} expected={expected_checksum!r}, "
            f"size={size} expected={expected_size})"
        )


def sha1_stream(stream: IO[bytes]) -> tuple[str, int]:
    """SHA-1 a one-shot stream and close it. Returns ``(checksum, size)``."""
    digest = hashlib.sha1()
    size = 0
    try:
        while chunk := stream.read(_CHUNK_SIZE):
            digest.update(chunk)
            size += len(chunk)
    finally:
        stream.close()
    return digest.hexdigest(), size


def _spool_to_tempfile(file: File) -> tuple[IO[bytes], str, int]:
    """Download ``file`` once into a tempfile, hashing as we go.

    Returns ``(tmp, checksum, size)``. Caller must close ``tmp`` (deletes the file).
    """
    digest = hashlib.sha1()
    size = 0
    tmp = tempfile.NamedTemporaryFile(prefix="objectstore-migrate-")
    try:
        with file.getfile() as stream:
            while chunk := stream.read(_CHUNK_SIZE):
                digest.update(chunk)
                tmp.write(chunk)
                size += len(chunk)
        tmp.flush()
        tmp.seek(0)
    except Exception:
        tmp.close()
        raise
    return tmp, digest.hexdigest(), size


def spool_and_validate_with_retry(
    file: File,
    *,
    expected_checksum: str | None,
    expected_size: int | None,
) -> tuple[IO[bytes], str, int]:
    """Download and validate a File, retrying filestore integrity mismatches.

    Returns ``(tmp, checksum, size)``. Caller must close ``tmp`` (deletes the file).
    """

    def attempt() -> tuple[IO[bytes], str, int]:
        tmp, checksum, size = _spool_to_tempfile(file)
        checksum_matches = expected_checksum is None or checksum == expected_checksum
        size_matches = expected_size is None or size == expected_size
        if checksum_matches and size_matches:
            return tmp, checksum, size

        tmp.close()
        raise FilestoreIntegrityError(
            checksum=checksum,
            expected_checksum=expected_checksum,
            size=size,
            expected_size=expected_size,
        )

    base_delay = exponential_delay(2)
    policy = ConditionalRetryPolicy(
        test_function=lambda attempt_number, error: (
            isinstance(error, FilestoreIntegrityError) and attempt_number < 3
        ),
        delay_function=lambda n: random.uniform(base_delay(n), base_delay(n) * 2),
    )
    return policy(attempt)


def get_object_with_retry(session: Session, storage_path: str) -> GetResponse:
    """Read back an uploaded object for verification, retrying failed reads without re-uploading."""

    def get_object() -> GetResponse:
        response = session.get(storage_path)
        if response is None:
            raise ObjectstoreIntegrityError("Object not found in Objectstore")
        return response

    base_delay = exponential_delay(2)
    policy = ConditionalRetryPolicy(
        test_function=lambda attempt_number, error: (
            not isinstance(error, ObjectstoreIntegrityError) and attempt_number <= 3
        ),
        delay_function=lambda n: random.uniform(base_delay(n), base_delay(n) * 2),
    )
    return policy(get_object)
