import zlib
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import chain, repeat
from typing import Any
from unittest.mock import MagicMock, patch

import msgspec
import pytest

from sentry.anomaly_detection.checkpoint import capture, replay
from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    hour_of,
    utc_minute,
)
from sentry.anomaly_detection.correlation.footprint import (
    FOOTPRINT_DEFERRED,
    FootprintResult,
    ServiceSlice,
    SliceStats,
    TraceFootprint,
)
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision, EvaluatorConfig
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.inputs import measurements, runs
from sentry.anomaly_detection.inputs.shapes import DailyShapes, compute
from sentry.anomaly_detection.inputs.trace_lookup import LookupKey, TraceLookup, footprint_key
from sentry.anomaly_detection.schedule import _MINUTE_WARMUP
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test

START = utc_minute(2025, 1, 1, 12, 0)
ENVIRONMENTS = ("production", "staging")


def users_key(project: Project, env: str = "production") -> SeriesKey:
    return SeriesKey(project.id, env, Signal.ERRORS, Metric.COUNT_UNIQUE_USER)


def shaped(project: Project, day: datetime) -> DailyShapes:
    """A day's shapes from a flat week of hourly users in each environment."""
    hourly = [
        SeriesRow(hour_of(START) - timedelta(days=days, hours=hours), users_key(project, env), 10.0)
        for env in ENVIRONMENTS
        for days in range(1, 8)
        for hours in (0, 1, 2)
    ]
    return compute(build(hourly), day, [project.id])


def users_spike(
    project: Project, start: datetime, end: datetime, recovered: datetime | None = None
) -> list[SeriesRow[Minute]]:
    """Ten users a minute in each environment, then 200 a minute from START - 5 minutes
    until `recovered`.

    Two series open together, so the evaluator asks for their footprints.
    """
    minutes = int((end - start) / timedelta(minutes=1))
    rows = []
    for env in ENVIRONMENTS:
        for index in range(minutes):
            ts = Minute(start + index * timedelta(minutes=1))
            spiking = ts >= START - timedelta(minutes=5) and (recovered is None or ts < recovered)
            value = 200.0 if spiking else 10.0
            rows.append(SeriesRow(ts, users_key(project, env), value))
    return rows


def capture_users_spike(
    organization: Organization,
    project: Project,
    start: Minute,
    end: Minute,
    footprint: FootprintResult = None,
    first_issues: Sequence[Episode] = (),
    recovered: datetime | None = None,
) -> tuple[capture.Capture, MagicMock, MagicMock]:
    """Capture `users_spike` over [start, end), answering every trace lookup with `footprint`."""

    def collect(
        org: object, projects: object, fetch_start: datetime, run_end: datetime, interval: str
    ) -> list[SeriesRow[Minute]]:
        return users_spike(project, fetch_start, run_end, recovered)

    with (
        patch.object(runs, "collect", side_effect=collect) as collect_rows,
        patch.object(
            runs,
            "collect_new_failure_modes",
            side_effect=chain([list(first_issues)], repeat([])),
        ),
        patch.object(
            capture,
            "collect_shapes",
            side_effect=lambda org, projects, day: shaped(project, day),
        ) as collect_shapes,
        patch.object(TraceLookup, "footprint", return_value=footprint),
    ):
        captured = capture.capture(organization, [project], start, end)
    return captured, collect_rows, collect_shapes


@cell_silo_test
class TestCapture(TestCase):
    def run_capture(
        self,
        start: Minute,
        end: Minute,
        footprint: FootprintResult = None,
        first_issues: Sequence[Episode] = (),
        recovered: datetime | None = None,
    ) -> tuple[capture.Capture, MagicMock, MagicMock]:
        return capture_users_spike(
            self.organization, self.project, start, end, footprint, first_issues, recovered
        )

    def test_collects_each_minute_like_the_worker(self) -> None:
        end = START + timedelta(minutes=3)

        captured, collect_rows, collect_shapes = self.run_capture(START, end)

        windows = [
            (START - _MINUTE_WARMUP, START + timedelta(minutes=1)),
            (START + timedelta(minutes=1), START + timedelta(minutes=2)),
            (START + timedelta(minutes=2), end),
        ]
        assert [entry.args[2:4] for entry in collect_rows.call_args_list] == windows
        assert [(run.fetch_start, run.end) for run in captured.runs] == windows
        assert [run.publish_from for run in captured.runs] == [
            START,
            START + timedelta(minutes=1),
            START + timedelta(minutes=2),
        ]
        collect_shapes.assert_called_once()

    def test_collects_without_the_environment_cache(self) -> None:
        cache_enabled: list[bool] = []

        def collect(
            org: object, projects: object, fetch_start: datetime, run_end: datetime, interval: str
        ) -> list[SeriesRow[Minute]]:
            cache_enabled.append(measurements._ENVIRONMENT_CACHE_ENABLED.get())
            return users_spike(self.project, fetch_start, run_end)

        def collect_shapes(org: object, projects: object, day: datetime) -> DailyShapes:
            cache_enabled.append(measurements._ENVIRONMENT_CACHE_ENABLED.get())
            return shaped(self.project, day)

        with (
            patch.object(runs, "collect", side_effect=collect),
            patch.object(runs, "collect_new_failure_modes", return_value=[]),
            patch.object(capture, "collect_shapes", side_effect=collect_shapes),
            patch.object(TraceLookup, "footprint", return_value=None),
        ):
            capture.capture(self.organization, [self.project], START, START + timedelta(minutes=2))

        # One shapes build and two minute runs, none of them through the cache.
        assert cache_enabled == [False, False, False]
        assert measurements._ENVIRONMENT_CACHE_ENABLED.get()

    def test_collects_shapes_for_each_day_it_crosses(self) -> None:
        start = utc_minute(2025, 1, 1, 23, 58)

        captured, _, collect_shapes = self.run_capture(start, start + timedelta(minutes=3))

        days = [utc_minute(2025, 1, 1), utc_minute(2025, 1, 2)]
        assert [entry.args[2] for entry in collect_shapes.call_args_list] == days
        assert [shapes.day for shapes in captured.shapes] == days

    def test_records_footprints_and_round_trips(self) -> None:
        footprint = TraceFootprint(
            {ServiceSlice(Service(self.project.id, "production"), None, ""): SliceStats(1.0, None)},
            Counter(),
        )

        captured, _, _ = self.run_capture(START, START + timedelta(minutes=2), footprint)

        recorded = [answer for run in captured.runs for answer in run.footprints]
        assert recorded
        assert {answer.key[0] for answer in recorded} <= {
            users_key(self.project, env) for env in ENVIRONMENTS
        }
        assert all(answer.footprint == footprint and not answer.deferred for answer in recorded)
        assert capture.decode(capture.encode(captured)) == captured

    def test_records_each_runs_lookups_by_footprint_key(self) -> None:
        asked: list[set[LookupKey]] = []

        def collect(
            org: object, projects: object, fetch_start: datetime, run_end: datetime, interval: str
        ) -> list[SeriesRow[Minute]]:
            asked.append(set())
            return users_spike(self.project, fetch_start, run_end)

        def footprint(
            lookup: TraceLookup, episode: Episode, observation_end: datetime
        ) -> FootprintResult:
            key = footprint_key(episode, observation_end)
            if key is not None:
                asked[-1].add(key)
            return None

        with (
            patch.object(runs, "collect", side_effect=collect),
            patch.object(runs, "collect_new_failure_modes", return_value=[]),
            patch.object(
                capture,
                "collect_shapes",
                side_effect=lambda org, projects, day: shaped(self.project, day),
            ),
            patch.object(TraceLookup, "footprint", side_effect=footprint, autospec=True),
        ):
            captured = capture.capture(
                self.organization, [self.project], START, START + timedelta(minutes=3)
            )

        assert any(asked)
        # Each run holds every key it asked for, once.
        for run, keys in zip(captured.runs, asked, strict=True):
            recorded = [answer.key for answer in run.footprints]
            assert len(recorded) == len(set(recorded))
            assert set(recorded) == keys

    def test_records_a_deferred_lookup(self) -> None:
        captured, _, _ = self.run_capture(START, START + timedelta(minutes=2), FOOTPRINT_DEFERRED)

        recorded = [answer for run in captured.runs for answer in run.footprints]
        assert recorded
        assert all(answer.deferred and answer.footprint is None for answer in recorded)

    def test_replay_answers_the_lookups_a_run_recorded(self) -> None:
        footprint = TraceFootprint(
            {ServiceSlice(Service(self.project.id, "production"), None, ""): SliceStats(1.0, None)},
            Counter(),
        )
        observation_end = START + timedelta(minutes=10)
        found = Episode(users_key(self.project), ChangeType.SPIKE, START, 200, 10, 0.9)
        deferred = Episode(
            users_key(self.project, "staging"), ChangeType.SPIKE, START, 200, 10, 0.9
        )
        found_key = footprint_key(found, observation_end)
        deferred_key = footprint_key(deferred, observation_end)
        assert found_key is not None and deferred_key is not None
        recorded = [
            capture.CapturedFootprint(found_key, footprint, deferred=False),
            capture.CapturedFootprint(deferred_key, None, deferred=True),
        ]
        lookup = capture.ReplayLookup(
            capture.CapturedRun(START, START, START + timedelta(minutes=1), [], [], recorded)
        )

        assert lookup.footprint(found, observation_end) == footprint
        # Fields outside the lookup key don't matter.
        assert lookup.footprint(found.replace(confidence=0.5), observation_end) == footprint
        assert lookup.footprint(deferred, observation_end) is FOOTPRINT_DEFERRED
        # An episode the real lookup wouldn't sample needs no recorded answer.
        dropped = Episode(users_key(self.project), ChangeType.DROP, START, 1, 10, 0.9)
        assert lookup.footprint(dropped, observation_end) is None
        # A later detection samples a window the run never looked up.
        later = found.replace(detected_at=START + timedelta(minutes=6))
        with pytest.raises(capture.MissingFootprint, match="no footprint lookup") as missing:
            lookup.footprint(later, observation_end)
        assert missing.value.key == footprint_key(later, observation_end)

    def test_replay_makes_the_decisions_made_during_capture(self) -> None:
        footprint = TraceFootprint(
            {ServiceSlice(Service(self.project.id, "production"), None, ""): SliceStats(1.0, None)},
            Counter(),
        )
        issue = Episode(
            SeriesKey(
                self.project.id, "production", Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, "1"
            ),
            ChangeType.NEW_FAILURE_MODE,
            START - timedelta(minutes=5),
            10.0,
            10.0,
            0.9,
            detected_at=START,
            issue_ids=(1,),
        )
        original_issue = issue.replace()
        made: list[AnomalyDecision] = []

        def advance_org(**kwargs: Any) -> Any:
            decisions, checkpoint = replay.advance_org(**kwargs)
            made.extend(decisions)
            return decisions, checkpoint

        with patch.object(capture, "advance_org", side_effect=advance_org):
            captured, _, _ = self.run_capture(
                START,
                START + timedelta(minutes=45),
                footprint,
                first_issues=[issue],
                recovered=START + timedelta(minutes=3),
            )

        # Opens, then the new issue's anomaly resolving, which needs the carried checkpoint.
        assert [decision.is_resolved for decision in made] == [False, False, True]
        assert capture.replay(capture.decode(capture.encode(captured))) == made
        # Evaluating a new issue doesn't change the episode the capture holds.
        assert capture.replay(captured) == made
        assert captured.runs[0].new_issues == [original_issue]

    def test_decode_rejects_another_version(self) -> None:
        envelope = capture._Envelope(
            capture.CAPTURE_VERSION + 1, msgspec.Raw(msgspec.msgpack.encode(None))
        )

        with pytest.raises(capture.CaptureVersionError, match="Capture version"):
            capture.decode(zlib.compress(msgspec.msgpack.encode(envelope)))

    def test_replay_can_replace_the_captured_config(self) -> None:
        captured, _, _ = self.run_capture(START, START + timedelta(minutes=2))
        override = EvaluatorConfig(rate_shifts=False)
        assert captured.config != override

        with patch.object(capture, "advance_org", wraps=replay.advance_org) as advance_org:
            replayed = list(capture.replay_runs(captured, override))

        assert [entry.run for entry in replayed] == captured.runs
        assert [entry.kwargs["config"] for entry in advance_org.call_args_list] == [
            override,
            override,
        ]
