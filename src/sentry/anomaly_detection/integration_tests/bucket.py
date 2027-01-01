"""Real anomaly detection cases, downloaded from GCS for one test session.

Captures and labels describe internal incidents, so they stay in the bucket: never commit them,
and never print their contents in test output.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Protocol

from google.auth.exceptions import DefaultCredentialsError
from google.cloud import storage

BUCKET = "sentry-anomaly-detection-evals-us"
PREFIX = "anomaly-detection/"
# Reading the bucket needs Google credentials, so tests only read it when asked to.
OPT_IN = "SENTRY_ANOMALY_DETECTION_INTEGRATION_TESTS"


class CaseBlob(Protocol):
    name: str

    def download_to_file(self, file_obj: IO[bytes]) -> None: ...


def list_case_blobs() -> Iterable[CaseBlob]:
    try:
        # Reading a bucket by name doesn't need a project, so any login works.
        client = storage.Client(project=None)
    except DefaultCredentialsError as e:
        raise RuntimeError(
            "Reading anomaly detection cases needs Google credentials: "
            "run `gcloud auth application-default login`"
        ) from e
    return client.bucket(BUCKET).list_blobs(prefix=PREFIX)


@contextmanager
def downloaded_cases(blobs: Iterable[CaseBlob], dest: Path) -> Iterator[Path]:
    """Mirror the blobs under PREFIX into `dest`, then delete `dest` on exit, even on failure.

    Objects keep their layout, such as `captures/v1/<case-id>.capture`. GCS replaces an object
    only once its upload completes, so reading while the capture job writes is safe: a case
    still being written is either missing or its previous capture.
    """
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for blob in blobs:
            relative = blob.name.removeprefix(PREFIX)
            # The console creates empty objects ending in "/" for folders.
            if not relative or relative.endswith("/"):
                continue
            path = dest / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as file:
                blob.download_to_file(file)
        yield dest
    finally:
        shutil.rmtree(dest)
