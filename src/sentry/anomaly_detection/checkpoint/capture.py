"""Captured detector inputs: what the minute worker read over a past window, for offline replay.

`capture` reruns the worker's input steps over [start, end) without publishing decisions or
storing state: a cold start with the warmup before `start`, then one run per minute, like
`schedule._run_organization` when it keeps up. The evaluator advances alongside with a recording
trace lookup, so the capture also holds every footprint it asked for.

A capture reads once ingestion settled, under the options current at capture time. The worker
reads each minute `_INGEST_DELAY` after it closes, so gaps from late ingestion don't show up.

`encode` and `decode` store a capture as versioned, compressed msgpack.
"""

from __future__ import annotations

import zlib
from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, NamedTuple

import msgspec

from sentry import get_revision
from sentry.anomaly_detection.checkpoint.codec import (
    EPISODE_ROW,
    episode_from_row,
    episode_row,
    restore_containers,
)
from sentry.anomaly_detection.checkpoint.replay import advance_org
from sentry.anomaly_detection.contracts import Episode, Hour, Minute, SeriesRow
from sentry.anomaly_detection.correlation.correlator import FootprintSource
from sentry.anomaly_detection.correlation.footprint import (
    FOOTPRINT_DEFERRED,
    FootprintResult,
    TraceFootprint,
)
from sentry.anomaly_detection.evaluation.baseline import MINUTE
from sentry.anomaly_detection.evaluation.organization import (
    AnomalyDecision,
    Checkpoint,
    EvaluatorConfig,
)
from sentry.anomaly_detection.inputs.measurements import bypass_environment_cache
from sentry.anomaly_detection.inputs.runs import collect_run_inputs
from sentry.anomaly_detection.inputs.shapes import DailyShapes, collect_shapes, day_of
from sentry.anomaly_detection.inputs.trace_lookup import LookupKey, TraceLookup, footprint_key
from sentry.anomaly_detection.schedule import _MINUTE_WARMUP, _evaluator_config

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project

# Bump whenever a captured type changes shape; replay rejects other versions.
CAPTURE_VERSION = 1


class CapturedFootprint(msgspec.Struct, frozen=True):
    """A lookup the evaluator asked for, keyed like `TraceLookup`'s cache.

    The key is all a lookup depends on, so a replay whose episodes differ elsewhere, such
    as in confidence, still finds the answer.
    """

    key: LookupKey
    footprint: TraceFootprint | None
    # The lookup's query budget was used up; replay answers FOOTPRINT_DEFERRED.
    deferred: bool


class CapturedRun(msgspec.Struct, frozen=True):
    """One worker run: inputs collected over [fetch_start, end), evaluated from `publish_from`."""

    fetch_start: datetime
    publish_from: Minute
    end: Minute
    rows: list[SeriesRow[Minute]]
    new_issues: list[Episode]
    # Each run has its own lookup budget, so a key deferred in one run can be answered in
    # the next.
    footprints: list[CapturedFootprint]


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


class CaptureVersionError(ValueError):
    """A capture from another CAPTURE_VERSION, which this code can't read."""


class MissingFootprint(ValueError):
    """Replay asked for a trace lookup the capture never recorded."""

    def __init__(self, key: LookupKey) -> None:
        super().__init__(f"The capture has no footprint lookup for {key}")
        self.key = key


class _Envelope(msgspec.Struct, frozen=True):
    version: int
    capture: msgspec.Raw


class _RecordingLookup:
    """Answers footprints from `lookup` and records each key's answer in `answers`."""

    def __init__(
        self, lookup: FootprintSource, answers: dict[LookupKey, CapturedFootprint]
    ) -> None:
        self._lookup = lookup
        self._answers = answers

    def footprint(self, episode: Episode, observation_end: Minute, /) -> FootprintResult:
        result = self._lookup.footprint(episode, observation_end)
        key = footprint_key(episode, observation_end)
        # Without a key there is nothing to sample, so replay needs no answer. Within a run a
        # key's answer doesn't change: lookups are cached and the budget only runs out.
        if key is not None and key not in self._answers:
            self._answers[key] = CapturedFootprint(
                key=key,
                footprint=None if result is FOOTPRINT_DEFERRED else result,
                deferred=result is FOOTPRINT_DEFERRED,
            )
        return result


class ReplayLookup:
    """Answers footprints from one captured run, as the run's `TraceLookup` did.

    Raises MissingFootprint for a lookup the run never recorded, such as another sample
    window after a detection timing change: answering None would read as a lookup that
    found no traces.
    """

    def __init__(self, run: CapturedRun) -> None:
        self._answers = {answer.key: answer for answer in run.footprints}

    def footprint(self, episode: Episode, observation_end: Minute, /) -> FootprintResult:
        key = footprint_key(episode, observation_end)
        if key is None:
            return None
        answer = self._answers.get(key)
        if answer is None:
            raise MissingFootprint(key)
        return FOOTPRINT_DEFERRED if answer.deferred else answer.footprint


class ReplayedRun(NamedTuple):
    run: CapturedRun
    decisions: Sequence[AnomalyDecision]
    # The evaluator's state after the run. The next run advances it in place, so read it
    # before resuming the iterator.
    checkpoint: Checkpoint


def replay_runs(captured: Capture, config: EvaluatorConfig | None = None) -> Iterator[ReplayedRun]:
    """Evaluate each captured run in order, as `capture` did.

    `config` replaces the captured config, to score a change that turns a stage on or off.
    """
    shapes_by_day = {shapes.day: shapes for shapes in captured.shapes}
    checkpoint: Checkpoint | None = None
    for run in captured.runs:
        decisions, checkpoint = advance_org(
            rows=run.rows,
            shapes=shapes_by_day[day_of(run.end)].series,
            start=run.publish_from,
            end=run.end,
            footprints=ReplayLookup(run),
            new_issues=run.new_issues,
            checkpoint=checkpoint,
            projects=captured.project_ids,
            config=captured.config if config is None else config,
        )
        yield ReplayedRun(run, decisions, checkpoint)


def replay(captured: Capture) -> list[AnomalyDecision]:
    """Evaluate each captured run in order, as `capture` did, and return the decisions."""
    return [decision for replayed in replay_runs(captured) for decision in replayed.decisions]


@bypass_environment_cache()
def capture(
    organization: Organization, projects: Sequence[Project], start: Minute, end: Minute
) -> Capture:
    """Collect what the worker reads to evaluate every minute in [start, end).

    Queries Snuba like the worker does, but publishes nothing and stores no state. It
    skips the environment cache, which the live worker shares and which doesn't know
    which window it was built for, so every run scans its own lookback instead.
    """
    if start >= end:
        raise ValueError("A capture needs at least one minute")
    config = _evaluator_config()
    project_ids = sorted(project.id for project in projects)
    shapes_by_day: dict[Hour, DailyShapes] = {}
    runs: list[CapturedRun] = []
    checkpoint: Checkpoint | None = None

    fetch_start: datetime = start - _MINUTE_WARMUP
    publish_from = start
    while publish_from < end:
        run_end = publish_from + MINUTE
        day = day_of(run_end)
        shapes = shapes_by_day.get(day)
        if shapes is None:
            shapes = shapes_by_day[day] = collect_shapes(organization, projects, day)
        rows, new_issues = collect_run_inputs(organization, projects, fetch_start, run_end, shapes)
        answers: dict[LookupKey, CapturedFootprint] = {}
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
        runs.append(
            CapturedRun(
                fetch_start=fetch_start,
                publish_from=publish_from,
                end=run_end,
                rows=rows,
                new_issues=new_issues,
                footprints=list(answers.values()),
            )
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
    )


def _enc_hook(obj: Any) -> Any:
    if isinstance(obj, Episode):
        return episode_row(obj)
    raise NotImplementedError(f"Cannot capture {type(obj).__name__}")


def _dec_hook(type_: Any, obj: Any) -> Any:
    if type_ is Episode:
        return episode_from_row(msgspec.convert(obj, EPISODE_ROW, dec_hook=_dec_hook))
    return restore_containers(type_, obj, _dec_hook)


def encode(captured: Capture) -> bytes:
    payload = msgspec.msgpack.encode(captured, enc_hook=_enc_hook)
    return zlib.compress(msgspec.msgpack.encode(_Envelope(CAPTURE_VERSION, msgspec.Raw(payload))))


def decode(blob: bytes) -> Capture:
    """Restore a capture; raises CaptureVersionError for one from another version."""
    envelope = msgspec.msgpack.decode(zlib.decompress(blob), type=_Envelope)
    if envelope.version != CAPTURE_VERSION:
        raise CaptureVersionError(f"Capture version {envelope.version} is not {CAPTURE_VERSION}")
    return msgspec.msgpack.decode(envelope.capture, type=Capture, dec_hook=_dec_hook)
