"""Checks on the real cases. They run only when SENTRY_ANOMALY_DETECTION_INTEGRATION_TESTS is set; see bucket.py."""

from __future__ import annotations

from pathlib import Path

from sentry.anomaly_detection.checkpoint.capture import CAPTURE_VERSION, decode


def test_every_capture_decodes(anomaly_detection_cases: Path) -> None:
    captures = sorted(
        (anomaly_detection_cases / "captures" / f"v{CAPTURE_VERSION}").glob("*.capture")
    )
    assert captures, f"No captures under captures/v{CAPTURE_VERSION} in the bucket"
    for path in captures:
        decode(path.read_bytes())
