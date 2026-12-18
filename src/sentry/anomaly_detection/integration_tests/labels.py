"""What the detector should find in each integration test case.

Each case has one TOML file, `labels/v<LABELS_VERSION>/<case-id>.toml`, next to its capture in
the bucket. Labels describe internal incidents, so they never go in the repo. The format:

    case = "inc-1234"             # the file name without `.toml`
    incident = "INC-1234"         # optional; cases of reviewed noise have none
    downsampled = true            # span data was past full resolution when captured

    [[detect]]                    # a real problem the detector must report
    series = { project_id = 1, env = "production", signal = "outbound_http", metric = "p95", dim_value = "example.com" }
    onset = 2025-01-01T20:21:00Z  # the first minute the problem shows in the data
    note = "p95 up 10x"    # optional

    [[noise]]                     # must not open an anomaly
    series = { project_id = 1, env = "production", signal = "errors" }
    start = 2025-01-01T19:00:00Z
    end = 2025-01-01T20:00:00Z

    [[same]]                      # these series belong in one anomaly
    series = [{ ... }, { ... }]
    note = "seen from both sides" # optional, also for apart

    [[apart]]                     # these series must never share one
    series = [{ ... }, { ... }]

    [[known_miss]]                # a real problem the detector misses, on purpose for now
    series = { ... }
    onset = 2025-01-01T20:21:00Z
    reason = "too sparse"

A series selector names `SeriesKey` fields; leave out `metric` or `dim_value` to match every
series in the slice. Times are unquoted TOML datetimes on a UTC minute. Anything else, such as an
unknown field, enum value or quoted time, fails to load.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import msgspec

from sentry.anomaly_detection.contracts import Metric, Minute, Signal, as_minute

# Bump whenever the format changes shape; labels live under `labels/v<version>/`.
LABELS_VERSION = 1


def _check_minute(field: str, t: Minute) -> None:
    try:
        as_minute(t)
    except ValueError as e:
        raise ValueError(f"`{field}`: {e}") from e


class SeriesSelector(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    project_id: int
    env: str
    signal: Signal
    # None matches any metric or dimension value in the slice.
    metric: Metric | None = None
    dim_value: str | None = None


class Detect(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    series: SeriesSelector
    onset: Minute
    note: str = ""

    def __post_init__(self) -> None:
        _check_minute("onset", self.onset)


class Noise(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    series: SeriesSelector
    start: Minute
    end: Minute

    def __post_init__(self) -> None:
        _check_minute("start", self.start)
        _check_minute("end", self.end)
        if self.start >= self.end:
            raise ValueError("`start` must be before `end`")


class SeriesGroup(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    series: Annotated[list[SeriesSelector], msgspec.Meta(min_length=2)]
    note: str = ""


class KnownMiss(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    series: SeriesSelector
    onset: Minute
    reason: Annotated[str, msgspec.Meta(min_length=1)]

    def __post_init__(self) -> None:
        _check_minute("onset", self.onset)


class CaseLabels(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    case: str
    downsampled: bool
    incident: str | None = None
    detect: list[Detect] = []
    noise: list[Noise] = []
    same: list[SeriesGroup] = []
    apart: list[SeriesGroup] = []
    known_miss: list[KnownMiss] = []


def load_labels(path: Path) -> CaseLabels:
    """Parse one case's labels; raises ValueError naming the file for anything malformed."""
    try:
        labels = msgspec.toml.decode(path.read_bytes(), type=CaseLabels)
    except msgspec.DecodeError as e:
        raise ValueError(f"{path.name}: {e}") from e
    if labels.case != path.stem:
        raise ValueError(f"{path.name}: `case` is {labels.case!r}, not the file name")
    return labels
