"""Checks on the real cases. They run only when SENTRY_ANOMALY_DETECTION_INTEGRATION_TESTS is set; see bucket.py."""

from __future__ import annotations

from pathlib import Path

from sentry.anomaly_detection.checkpoint.capture import CAPTURE_VERSION, decode
from sentry.anomaly_detection.integration_tests.labels import LABELS_VERSION, load_labels


def test_every_capture_decodes(anomaly_detection_cases: Path) -> None:
    captures = sorted(
        (anomaly_detection_cases / "captures" / f"v{CAPTURE_VERSION}").glob("*.capture")
    )
    assert captures, f"No captures under captures/v{CAPTURE_VERSION} in the bucket"
    for path in captures:
        decode(path.read_bytes())


def test_every_label_file_loads_and_has_a_capture(anomaly_detection_cases: Path) -> None:
    labels = sorted((anomaly_detection_cases / "labels" / f"v{LABELS_VERSION}").glob("*.toml"))
    assert labels, f"No labels under labels/v{LABELS_VERSION} in the bucket"
    for path in labels:
        load_labels(path)
    captured = {
        path.stem
        for path in (anomaly_detection_cases / "captures" / f"v{CAPTURE_VERSION}").glob("*.capture")
    }
    assert sorted(path.stem for path in labels if path.stem not in captured) == []
