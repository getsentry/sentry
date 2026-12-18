from __future__ import annotations

import re
from pathlib import Path

import pytest

from sentry.anomaly_detection.contracts import Metric, Signal, utc_minute
from sentry.anomaly_detection.integration_tests.labels import (
    CaseLabels,
    Detect,
    KnownMiss,
    Noise,
    SeriesGroup,
    SeriesSelector,
    load_labels,
)

ERRORS = '{ project_id = 1, env = "production", signal = "errors" }'
HTTP_P95 = (
    '{ project_id = 1, env = "production", signal = "outbound_http", metric = "p95",'
    ' dim_value = "example.com" }'
)
DETECT = f"""
[[detect]]
series = {HTTP_P95}
onset = 2025-01-01T20:21:00Z
"""


def write_labels(directory: Path, body: str, case: str = "inc-1") -> Path:
    path = directory / f"{case}.toml"
    path.write_text(f'case = "inc-1"\ndownsampled = true\n{body}')
    return path


def test_loads_every_kind_of_label(tmp_path: Path) -> None:
    path = write_labels(
        tmp_path,
        f"""
incident = "INC-1"

[[detect]]
series = {HTTP_P95}
onset = 2025-01-01T20:21:00Z
note = "p95 up"

[[noise]]
series = {ERRORS}
start = 2025-01-01T19:00:00Z
end = 2025-01-01T20:00:00Z

[[same]]
series = [{HTTP_P95}, {ERRORS}]
note = "one outage"

[[apart]]
series = [{ERRORS}, {HTTP_P95}]

[[known_miss]]
series = {ERRORS}
onset = 2025-01-01T20:30:00Z
reason = "too sparse"
""",
    )
    errors = SeriesSelector(1, "production", Signal.ERRORS)
    http_p95 = SeriesSelector(
        1, "production", Signal.OUTBOUND_HTTP, Metric.P95_DURATION, "example.com"
    )

    assert load_labels(path) == CaseLabels(
        case="inc-1",
        downsampled=True,
        incident="INC-1",
        detect=[Detect(http_p95, utc_minute(2025, 1, 1, 20, 21), "p95 up")],
        noise=[Noise(errors, utc_minute(2025, 1, 1, 19, 0), utc_minute(2025, 1, 1, 20, 0))],
        same=[SeriesGroup([http_p95, errors], "one outage")],
        apart=[SeriesGroup([errors, http_p95])],
        known_miss=[KnownMiss(errors, utc_minute(2025, 1, 1, 20, 30), "too sparse")],
    )


def test_a_case_needs_no_labels_of_any_kind(tmp_path: Path) -> None:
    assert load_labels(write_labels(tmp_path, "")) == CaseLabels(case="inc-1", downsampled=True)


@pytest.mark.parametrize(
    ("body", "error"),
    [
        pytest.param('owner = "me"', "unknown field `owner`", id="unknown field"),
        pytest.param(
            DETECT.replace('signal = "outbound_http"', 'signal = "outbound_http", team = "x"'),
            "unknown field `team`",
            id="unknown selector field",
        ),
        pytest.param(
            DETECT.replace('"outbound_http"', '"http"'),
            "Invalid enum value 'http'",
            id="bad signal",
        ),
        pytest.param(DETECT.replace('"p95"', '"p99"'), "Invalid enum value 'p99'", id="bad metric"),
        pytest.param(
            DETECT.replace("20:21:00Z", "20:21:30Z"),
            "`onset`: Expected a UTC minute",
            id="mid-minute",
        ),
        pytest.param(
            DETECT.replace("20:21:00Z", "20:21:00+02:00"),
            "`onset`: Expected a UTC minute",
            id="not UTC",
        ),
        pytest.param(
            DETECT.replace("20:21:00Z", "20:21:00"),
            "`onset`: Expected a UTC minute",
            id="no timezone",
        ),
        pytest.param(
            DETECT.replace("2025-01-01T20:21:00Z", '"2025-01-01T20:21:00Z"'),
            "Expected `datetime`, got `str`",
            id="quoted time",
        ),
        pytest.param(
            DETECT.replace("onset = 2025-01-01T20:21:00Z", ""),
            "missing required field `onset`",
            id="missing onset",
        ),
        pytest.param(
            f"""
[[noise]]
series = {ERRORS}
start = 2025-01-01T20:00:00Z
end = 2025-01-01T20:00:00Z
""",
            "`start` must be before `end`",
            id="empty noise window",
        ),
        pytest.param(
            f"[[same]]\nseries = [{ERRORS}]", "Expected `array` of length >= 2", id="group of one"
        ),
        pytest.param(
            f'[[known_miss]]\nseries = {ERRORS}\nonset = 2025-01-01T20:30:00Z\nreason = ""',
            "Expected `str` of length >= 1",
            id="known miss without a reason",
        ),
        pytest.param("[[detect]", "Expected ']]'", id="malformed TOML"),
    ],
)
def test_rejects_malformed_labels(tmp_path: Path, body: str, error: str) -> None:
    path = write_labels(tmp_path, body)

    with pytest.raises(ValueError, match=f"^inc-1.toml: .*{re.escape(error)}"):
        load_labels(path)


def test_rejects_a_case_that_doesnt_match_the_file_name(tmp_path: Path) -> None:
    path = write_labels(tmp_path, "", case="inc-2")

    with pytest.raises(ValueError, match="^inc-2.toml: `case` is 'inc-1', not the file name"):
        load_labels(path)
