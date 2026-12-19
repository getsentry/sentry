from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest

from sentry.anomaly_detection.integration_tests.bucket import (
    OPT_IN,
    downloaded_cases,
    list_case_blobs,
)


@pytest.fixture(scope="session")
def anomaly_detection_cases(tmp_path_factory: pytest.TempPathFactory) -> Generator[Path]:
    """A temp dir, outside the repo, with every case in the bucket; deleted after the session."""
    if not os.environ.get(OPT_IN):
        pytest.skip(f"Set {OPT_IN}=1 to run against real anomaly detection cases")
    with downloaded_cases(
        list_case_blobs(), tmp_path_factory.mktemp("anomaly-detection-cases")
    ) as cases:
        yield cases
