from __future__ import annotations

import zlib
from collections import Counter
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import msgspec
import pytest

from sentry.anomaly_detection.checkpoint import capture
from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    Metric,
    Minute,
    SeriesKey,
    Service,
    Signal,
)
from sentry.anomaly_detection.correlation.correlator import Anomaly, CorrelationState, MemberState
from sentry.anomaly_detection.correlation.footprint import ServiceSlice, SliceStats, TraceFootprint
from sentry.anomaly_detection.evaluation.organization import (
    Checkpoint,
    EvaluatorConfig,
    EvaluatorState,
)
from sentry.anomaly_detection.integration_tests import harness
from sentry.anomaly_detection.integration_tests.harness import (
    AnomalyTimeline,
    CaseStatus,
    run_case,
    run_cases,
)
from sentry.anomaly_detection.integration_tests.labels import CaseLabels
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test
from tests.sentry.anomaly_detection.test_capture import START, capture_users_spike

MINUTE = timedelta(minutes=1)
FIRST = START
SECOND = Minute(START + MINUTE)
USERS = SeriesKey(1, "production", Signal.ERRORS, Metric.COUNT_UNIQUE_USER)
REQUESTS = SeriesKey(1, "production", Signal.REQUESTS, Metric.COUNT)
LABELS = CaseLabels(case="inc-1", downsampled=False)
CAPTURED = capture.Capture(
    revision=None,
    organization_id=1,
    project_ids=[1],
    start=FIRST,
    end=Minute(SECOND + MINUTE),
    config=EvaluatorConfig(),
    shapes=[],
    runs=[],
)


def anomaly(
    anomaly_id: str, series: Sequence[SeriesKey], opened_at: Minute, closed_at: Minute | None = None
) -> Anomaly:
    episodes = [Episode(key, ChangeType.SPIKE, opened_at, 200.0, 10.0, 0.9) for key in series]
    return Anomaly(
        id=AnomalyKey(anomaly_id),
        opened_at=opened_at,
        root=episodes[0],
        last_activity=opened_at,
        localization="",
        closed_at=closed_at,
        members={episode.key: MemberState(episode, 1.0) for episode in episodes},
    )


def replayed(
    minute: Minute, open: Sequence[Anomaly] = (), closed: Sequence[Anomaly] = ()
) -> capture.ReplayedRun:
    state = EvaluatorState(
        correlation=CorrelationState(
            open_anomalies={a.id: a for a in open}, closed_anomalies={a.id: a for a in closed}
        )
    )
    run = capture.CapturedRun(minute, minute, Minute(minute + MINUTE), [], [], [])
    return capture.ReplayedRun(run, [], Checkpoint({}, {}, state))


def run_with_states(*runs: capture.ReplayedRun) -> dict[AnomalyKey, AnomalyTimeline]:
    with patch.object(harness, "replay_runs", return_value=iter(runs)):
        result = run_case(CAPTURED, LABELS)
    assert result.status is CaseStatus.OK
    return result.anomalies


def test_keeps_members_the_evaluator_pruned() -> None:
    anomalies = run_with_states(
        replayed(FIRST, open=[anomaly("a", [USERS, REQUESTS], FIRST)]),
        replayed(SECOND, open=[anomaly("a", [USERS], FIRST)]),
    )

    assert anomalies == {
        AnomalyKey("a"): AnomalyTimeline(FIRST, members={USERS: FIRST, REQUESTS: FIRST})
    }


def test_records_an_anomaly_merged_into_another() -> None:
    anomalies = run_with_states(
        replayed(FIRST, open=[anomaly("a", [USERS], FIRST), anomaly("b", [REQUESTS], FIRST)]),
        replayed(SECOND, open=[anomaly("a", [USERS, REQUESTS], FIRST)]),
    )

    assert anomalies == {
        AnomalyKey("a"): AnomalyTimeline(FIRST, members={USERS: FIRST, REQUESTS: SECOND}),
        AnomalyKey("b"): AnomalyTimeline(
            FIRST, closed_at=SECOND, merged=True, members={REQUESTS: FIRST}
        ),
    }


def test_a_pruned_closed_anomaly_keeps_its_close() -> None:
    anomalies = run_with_states(
        replayed(FIRST, closed=[anomaly("a", [USERS], FIRST, closed_at=FIRST)]),
        replayed(SECOND),
    )

    assert anomalies == {AnomalyKey("a"): AnomalyTimeline(FIRST, FIRST, members={USERS: FIRST})}


def test_replays_with_the_given_config() -> None:
    override = EvaluatorConfig(novelty_admission=False)

    with patch.object(harness, "replay_runs", return_value=iter([])) as replay_runs:
        run_case(CAPTURED, LABELS, override)

    replay_runs.assert_called_once_with(CAPTURED, override)


@cell_silo_test
class TestRunCases(TestCase):
    @pytest.fixture(autouse=True)
    def _cases(self, tmp_path: Path) -> None:
        self.cases = tmp_path
        (tmp_path / "captures" / "v1").mkdir(parents=True)
        (tmp_path / "labels" / "v1").mkdir(parents=True)

    def add_case(self, case: str, blob: bytes) -> None:
        (self.cases / "captures" / "v1" / f"{case}.capture").write_bytes(blob)
        (self.cases / "labels" / "v1" / f"{case}.toml").write_text(
            f'case = "{case}"\ndownsampled = false\n'
        )

    def test_reports_each_case_and_keeps_going(self) -> None:
        footprint = TraceFootprint(
            {ServiceSlice(Service(self.project.id, "production"), None, ""): SliceStats(1.0, None)},
            Counter(),
        )
        captured, _, _ = capture_users_spike(
            self.organization, self.project, START, Minute(START + 5 * MINUTE), footprint
        )
        unrecorded = msgspec.structs.replace(
            captured, runs=[msgspec.structs.replace(run, footprints=[]) for run in captured.runs]
        )
        newer = capture._Envelope(
            capture.CAPTURE_VERSION + 1, msgspec.Raw(msgspec.msgpack.encode(None))
        )
        self.add_case("a-newer-version", zlib.compress(msgspec.msgpack.encode(newer)))
        self.add_case("b-needs-recapture", capture.encode(unrecorded))
        self.add_case("c-ok", capture.encode(captured))

        results = run_cases(self.cases)

        assert [(result.case, result.status) for result in results] == [
            ("a-newer-version", CaseStatus.BAD_VERSION),
            ("b-needs-recapture", CaseStatus.NEEDS_RECAPTURE),
            ("c-ok", CaseStatus.OK),
        ]
        newer_version, needs_recapture, ok = results
        assert "Capture version" in newer_version.detail
        assert "no footprint lookup" in needs_recapture.detail
        assert needs_recapture.decisions == [] and needs_recapture.anomalies == {}
        assert ok.labels == CaseLabels(case="c-ok", downsampled=False)
        assert ok.decisions == capture.replay(captured)
        assert ok.anomalies
        users = {
            SeriesKey(self.project.id, env, Signal.ERRORS, Metric.COUNT_UNIQUE_USER)
            for env in ("production", "staging")
        }
        assert {key for timeline in ok.anomalies.values() for key in timeline.members} == users

    def test_raises_for_a_label_without_a_capture(self) -> None:
        (self.cases / "labels" / "v1" / "inc-1.toml").write_text(
            'case = "inc-1"\ndownsampled = false\n'
        )

        with pytest.raises(FileNotFoundError, match="inc-1.capture"):
            run_cases(self.cases)
