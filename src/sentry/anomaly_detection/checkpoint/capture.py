"""Captured detector inputs: what the minute worker read over a past window, for offline replay.

`capture` reruns the worker's input steps for an organization over [start, end) without
publishing decisions or storing state: a cold start that collects the warmup before `start`,
then one run per minute, as `schedule._run_organization` advances when it keeps up. Each run
collects through the worker's own functions, so a capture holds the slices, zeros and gaps the
worker would read once ingestion settled, under the options current at capture time. The worker
reads each minute `_INGEST_DELAY` after it closes, so gaps from late ingestion don't show up in a
capture. The evaluator advances alongside with a recording trace lookup, so the capture also
holds every footprint it asked for.

`encode` and `decode` store a capture as versioned, compressed msgpack.
"""

from __future__ import annotations

import zlib
from collections.abc import Sequence
from datetime import datetime
from types import GenericAlias
from typing import TYPE_CHECKING, Any

import msgspec

from sentry import get_revision
from sentry.anomaly_detection.checkpoint.codec import _EPISODE_FIELDS, _containers
from sentry.anomaly_detection.checkpoint.replay import advance_org
from sentry.anomaly_detection.contracts import Episode, Hour, Minute, SeriesRow
from sentry.anomaly_detection.correlation.correlator import FootprintSource
from sentry.anomaly_detection.correlation.footprint import (
    FOOTPRINT_DEFERRED,
    FootprintResult,
    TraceFootprint,
)
from sentry.anomaly_detection.evaluation.baseline import MINUTE
from sentry.anomaly_detection.evaluation.organization import Checkpoint, EvaluatorConfig
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.inputs.measurements import collect
from sentry.anomaly_detection.inputs.new_failures import (
    collect_new_failure_modes,
    new_failure_thresholds,
)
from sentry.anomaly_detection.inputs.shapes import LOOKBACK, DailyShapes, compute, day_of
from sentry.anomaly_detection.inputs.trace_lookup import TraceLookup
from sentry.anomaly_detection.schedule import _MINUTE_WARMUP, _evaluator_config

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project

# Bump whenever a captured type changes shape; replay rejects other versions.
CAPTURE_VERSION = 1

_EPISODE_ROW = GenericAlias(tuple, tuple(_EPISODE_FIELDS.values()))


class CapturedRun(msgspec.Struct, frozen=True):
    """One worker run: inputs collected over [fetch_start, end), evaluated from `publish_from`."""

    fetch_start: datetime
    publish_from: Minute
    end: Minute
    rows: list[SeriesRow[Minute]]
    new_issues: list[Episode]


class CapturedFootprint(msgspec.Struct, frozen=True):
    """A footprint the evaluator asked for, with the episode as it was when it asked."""

    episode: Episode
    observation_end: Minute
    footprint: TraceFootprint | None
    # The lookup's query budget was used up; replay answers FOOTPRINT_DEFERRED.
    deferred: bool


class Capture(msgspec.Struct, frozen=True):
    # The sentry revision that collected it, which decides what the inputs mean.
    revision: str | None
    organization_id: int
    project_ids: list[int]
    start: Minute
    end: Minute
    config: EvaluatorConfig
    shapes: list[DailyShapes]
    runs: list[CapturedRun]
    footprints: list[CapturedFootprint]


class _Envelope(msgspec.Struct, frozen=True):
    version: int
    capture: msgspec.Raw


class _RecordingLookup:
    """Answers footprints from `lookup` and records each answer in `answers`."""

    def __init__(self, lookup: FootprintSource, answers: list[CapturedFootprint]) -> None:
        self._lookup = lookup
        self._answers = answers

    def footprint(self, episode: Episode, observation_end: Minute, /) -> FootprintResult:
        result = self._lookup.footprint(episode, observation_end)
        deferred = result is FOOTPRINT_DEFERRED
        self._answers.append(
            CapturedFootprint(
                # The evaluator keeps updating the episode after it asks.
                episode=episode.replace(),
                observation_end=observation_end,
                footprint=None if result is FOOTPRINT_DEFERRED else result,
                deferred=deferred,
            )
        )
        return result


def collect_shapes(
    organization: Organization, projects: Sequence[Project], day: datetime
) -> DailyShapes:
    """Shape the hourly history behind `day` like `shapes.build_shapes`, storing nothing.

    `build_shapes` shapes one project at a time to bound memory; the result is the same.
    """
    history = collect(organization, projects, day - LOOKBACK, day, "1h")
    return compute(build(history), day, [project.id for project in projects])


def capture(
    organization: Organization, projects: Sequence[Project], start: Minute, end: Minute
) -> Capture:
    """Collect what the worker would read, once ingestion settled, to evaluate every minute
    in [start, end).

    Queries Snuba like the worker does, but publishes nothing and stores no state.
    """
    if start >= end:
        raise ValueError("A capture needs at least one minute")
    config = _evaluator_config()
    project_ids = sorted(project.id for project in projects)
    shapes_by_day: dict[Hour, DailyShapes] = {}
    runs: list[CapturedRun] = []
    answers: list[CapturedFootprint] = []
    checkpoint: Checkpoint | None = None

    fetch_start: datetime = start - _MINUTE_WARMUP
    publish_from = start
    while publish_from < end:
        run_end = publish_from + MINUTE
        day = day_of(run_end)
        shapes = shapes_by_day.get(day)
        if shapes is None:
            shapes = shapes_by_day[day] = collect_shapes(organization, projects, day)
        rows = collect(organization, projects, fetch_start, run_end, "1m")
        new_issues = collect_new_failure_modes(
            organization, projects, new_failure_thresholds(shapes), fetch_start, run_end
        )
        # The evaluator updates the episodes it is given, so keep them as collected.
        runs.append(
            CapturedRun(
                fetch_start=fetch_start,
                publish_from=publish_from,
                end=run_end,
                rows=rows,
                new_issues=[episode.replace() for episode in new_issues],
            )
        )
        _, checkpoint = advance_org(
            rows=rows,
            shapes=shapes.series,
            start=publish_from,
            end=run_end,
            # The worker builds a lookup, and so a lookup budget, per run.
            footprints=_RecordingLookup(TraceLookup(organization, projects), answers),
            new_issues=new_issues,
            checkpoint=checkpoint,
            projects=project_ids,
            config=config,
        )
        fetch_start = publish_from = run_end

    return Capture(
        revision=get_revision(),
        organization_id=organization.id,
        project_ids=project_ids,
        start=start,
        end=end,
        config=config,
        shapes=[shapes_by_day[day] for day in sorted(shapes_by_day)],
        runs=runs,
        footprints=answers,
    )


def _enc_hook(obj: Any) -> Any:
    if isinstance(obj, Episode):
        return tuple(getattr(obj, name) for name in _EPISODE_FIELDS)
    raise NotImplementedError(f"Cannot capture {type(obj).__name__}")


def _dec_hook(type_: Any, obj: Any) -> Any:
    if type_ is Episode:
        row = msgspec.convert(obj, _EPISODE_ROW, dec_hook=_dec_hook)
        return Episode(**dict(zip(_EPISODE_FIELDS, row)))
    return _containers(type_, obj, _dec_hook)


def encode(captured: Capture) -> bytes:
    payload = msgspec.msgpack.encode(captured, enc_hook=_enc_hook)
    return zlib.compress(msgspec.msgpack.encode(_Envelope(CAPTURE_VERSION, msgspec.Raw(payload))))


def decode(blob: bytes) -> Capture:
    """Restore a capture; raises ValueError for one from another version."""
    envelope = msgspec.msgpack.decode(zlib.decompress(blob), type=_Envelope)
    if envelope.version != CAPTURE_VERSION:
        raise ValueError(f"Capture version {envelope.version} is not {CAPTURE_VERSION}")
    return msgspec.msgpack.decode(envelope.capture, type=Capture, dec_hook=_dec_hook)
