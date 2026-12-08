from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from sentry.anomaly_detection.checkpoint import codec
from sentry.anomaly_detection.checkpoint.replay import advance_org, snapshot
from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    Metric,
    SeriesKey,
    SeriesRow,
    Signal,
    Urgency,
)
from sentry.anomaly_detection.correlation.correlator import (
    Anomaly,
    AnomalyAction,
    MemberState,
    episode_key,
)
from sentry.anomaly_detection.evaluation.deviations import FrozenBaseline, SeriesState
from sentry.anomaly_detection.evaluation.novelty import Novelty, Verdict
from sentry.anomaly_detection.evaluation.organization import (
    EvaluatorConfig,
    OrgEvaluator,
    evaluate_org,
)
from sentry.anomaly_detection.inputs.shapes import SeriesShape
from tests.sentry.anomaly_detection.test_helpers import NoFootprints

T0 = datetime(2020, 11, 2, 12, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
PROJECT = 42


def _db_row(t: datetime, metric: Metric, value: float) -> SeriesRow:
    return SeriesRow(t, SeriesKey(PROJECT, "prod", Signal.OUTBOUND_DB, metric, "primary"), value)


def latency_rows(
    *, spike_end: int, missing_from: int | None = None, end: int = 250
) -> list[SeriesRow]:
    rows: list[SeriesRow] = []
    for i in range(end):
        t = T0 + i * MINUTE
        if missing_from is not None and missing_from <= i < spike_end:
            # The dependency percentile still appears, but its sample count is absent.
            rows.append(_db_row(t, Metric.P95_DURATION, 0.0))
            continue
        p95 = (30.0 + i % 3) * (15 if 120 <= i < spike_end else 1)
        rows.extend(
            [
                _db_row(t, Metric.P95_DURATION, p95),
                _db_row(t, Metric.COUNT_SAMPLE, 500.0),
            ]
        )
    return rows


def test_minute_observations_open_and_resolve_the_same_anomaly() -> None:
    start = T0 + 120 * MINUTE
    end = T0 + 250 * MINUTE
    rows = latency_rows(spike_end=165)
    (opened, resolved) = evaluate_org(
        rows=rows,
        shapes={},
        start=start,
        end=end,
        footprints=NoFootprints(),
        projects=(PROJECT,),
    )

    assert not opened.is_resolved
    assert opened.urgency == Urgency.MEDIUM
    assert opened.project_id == 42
    assert opened.env == "prod"
    assert opened.evidence["actual"] == 480.0
    assert opened.evidence["started_at"] == start.isoformat()
    # The root's own slice is evidence; nothing from other series is.
    assert opened.evidence["dimension_value"] == "primary"
    assert opened.timestamp >= start + 30 * MINUTE
    assert resolved == replace(opened, timestamp=resolved.timestamp, is_resolved=True)
    assert T0 + 165 * MINUTE < resolved.timestamp < end

    # A fresh replay with a different input order computes the same identity and lifecycle.
    assert [opened, resolved] == evaluate_org(
        rows=rows[::-1],
        shapes={},
        start=start,
        end=end,
        footprints=NoFootprints(),
        projects=(PROJECT,),
    )


def test_absent_sample_source_does_not_resolve_an_open_change() -> None:
    start = T0 + 120 * MINUTE
    gap_end = T0 + 230 * MINUTE
    end = T0 + 300 * MINUTE
    rows = latency_rows(spike_end=230, missing_from=165, end=300)
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    before_gap = [row for row in rows if row.ts < gap_end]
    after_gap = [row for row in rows if row.ts >= gap_end]
    (opened,) = evaluator.advance(rows=before_gap, shapes={}, start=start, end=gap_end)
    assert not opened.is_resolved

    (resolved,) = evaluator.advance(rows=after_gap, shapes={}, start=gap_end, end=end)
    assert resolved.timestamp > gap_end
    assert resolved == replace(opened, timestamp=resolved.timestamp, is_resolved=True)


def test_unusual_but_short_single_slowdown_does_not_qualify() -> None:
    start = T0 + 120 * MINUTE
    # Past the 30 minutes a lone latency anomaly needs before it can qualify on duration.
    end = T0 + 160 * MINUTE
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    assert not evaluator.advance(rows=latency_rows(spike_end=132), shapes={}, start=start, end=end)
    (anomaly,) = evaluator.correlator.anomalies
    assert anomaly.urgency == Urgency.LOW
    assert anomaly.closed_at is None

    # The same slowdown, lasting through the window, does publish.
    lasting = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    (opened,) = lasting.advance(rows=latency_rows(spike_end=200), shapes={}, start=start, end=end)
    assert not opened.is_resolved
    assert opened.timestamp >= start + 30 * MINUTE


def _routine_slowdown_rows(*, episode_minutes: int = 5) -> list[SeriesRow]:
    rows: list[SeriesRow] = []
    short_episodes = [(i, i + episode_minutes) for i in range(120, 480, 60)]
    for i in range(550):
        t = T0 + i * MINUTE
        slow = i >= 480 or any(lo <= i < hi for lo, hi in short_episodes)
        rows.extend(
            [
                _db_row(t, Metric.P95_DURATION, 450.0 if slow else 30.0),
                _db_row(t, Metric.COUNT_SAMPLE, 500.0),
            ]
        )
    return rows


def test_routine_slowdown_qualifies_when_it_lasts_unusually_long() -> None:
    start = T0 + 480 * MINUTE
    duration_look = start + 60 * MINUTE
    rows = _routine_slowdown_rows()

    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    assert not evaluator.advance(rows=rows, shapes={}, start=start, end=duration_look)
    (routine,) = evaluator.state.admission.routine.values()
    assert routine.start == start and routine.sustained_at is not None

    (opened,) = evaluator.advance(
        rows=rows, shapes={}, start=duration_look, end=duration_look + MINUTE
    )
    assert opened.timestamp == duration_look
    assert not opened.is_resolved
    assert not evaluator.state.admission.routine


def _routine_slowdown_with_gap_rows(
    gap_start: datetime, healthy_return: datetime, unsupported_return: datetime
) -> list[SeriesRow]:
    """No rows in [gap_start, healthy_return), then a healthy minute, then a slow minute
    without enough samples, then the slowdown again."""
    rows: list[SeriesRow] = []
    for row in _routine_slowdown_rows():
        if gap_start <= row.ts < healthy_return:
            continue
        if row.ts == healthy_return and row.key.metric == Metric.P95_DURATION:
            row = row._replace(value=30.0)
        elif row.ts == unsupported_return and row.key.metric == Metric.COUNT_SAMPLE:
            row = row._replace(value=1.0)
        rows.append(row)
    return rows


def test_duration_promotion_waits_for_supported_anomaly_after_gap() -> None:
    start = T0 + 480 * MINUTE
    first_look = start + 60 * MINUTE
    healthy_return = first_look + 5 * MINUTE
    unsupported_return = healthy_return + MINUTE
    supported_return = unsupported_return + MINUTE
    rows = _routine_slowdown_with_gap_rows(first_look, healthy_return, unsupported_return)
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    assert not evaluator.advance(rows=rows, shapes={}, start=start, end=first_look)
    checkpoint = codec.decode(codec.encode(snapshot(evaluator, first_look)))

    assert not evaluator.advance(rows=rows, shapes={}, start=first_look, end=supported_return)
    (routine,) = evaluator.state.admission.routine.values()
    assert evaluator.novelty.observed_duration(routine, supported_return) == 61
    assert not evaluator.state.admission.next_duration_check_minutes

    expected = evaluator.advance(
        rows=rows, shapes={}, start=supported_return, end=supported_return + MINUTE
    )
    (opened,) = expected
    assert opened.timestamp == supported_return and not opened.is_resolved
    assert routine.detected_at == supported_return

    # A restarted poll catches up through the gap and healthy return, publishing
    # exactly what the uninterrupted evaluator published from the checkpoint on.
    restarted, _ = advance_org(
        rows=rows,
        shapes={},
        start=first_look,
        end=supported_return + MINUTE,
        footprints=NoFootprints(),
        projects=(PROJECT,),
        checkpoint=checkpoint,
    )
    assert list(restarted) == [opened]


def _key_latency_rows(key: SeriesKey, p95s: list[float], samples: float) -> list[SeriesRow]:
    """A p95 and sample count for `key` at each minute from T0."""
    rows = []
    for i, p95 in enumerate(p95s):
        for metric, value in ((key.metric, p95), (Metric.COUNT_SAMPLE, samples)):
            rows.append(
                SeriesRow(
                    T0 + i * MINUTE,
                    SeriesKey(key.project_id, key.env, key.signal, metric, key.dim_value),
                    value,
                )
            )
    return rows


@contextmanager
def _recorded_verdicts(novelty: Novelty, method: str) -> Iterator[dict[SeriesKey, Verdict]]:
    """Record the verdict each call to `novelty.<method>` returns, by series."""
    verdicts: dict[SeriesKey, Verdict] = {}
    judge = getattr(novelty, method)

    def record(episode: Episode, amount: float, minute: datetime) -> Verdict:
        verdicts[episode.key] = verdict = judge(episode, amount, minute)
        return verdict

    with patch.object(novelty, method, record):
        yield verdicts


def test_duration_judgment_does_not_see_backdated_peer_opened_on_same_tick() -> None:
    start = T0 + 480 * MINUTE
    duration_look = start + 60 * MINUTE
    peer_key = SeriesKey(PROJECT, "prod", Signal.OUTBOUND_DB, Metric.P95_DURATION, "peer")
    peer_p95s = [450.0 if i in (536, 538, 540) else 30.0 for i in range(541)]
    rows = _routine_slowdown_rows(episode_minutes=3) + _key_latency_rows(peer_key, peer_p95s, 500.0)
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    evaluator.deviations.config = replace(evaluator.deviations.config, recovery_minutes_to_close=1)
    assert not evaluator.advance(rows=rows, shapes={}, start=start, end=duration_look)
    (routine,) = evaluator.state.admission.routine.values()
    # Only the peer's four backdated minutes qualify; the past episodes lasted three.
    evaluator.novelty.cfg = replace(evaluator.novelty.cfg, comparable=15.0)
    prior = evaluator.novelty.judge_duration(routine, 60, duration_look)
    assert prior.unusual

    with _recorded_verdicts(evaluator.novelty, "judge_duration") as verdicts:
        evaluator.advance(rows=rows, shapes={}, start=duration_look, end=duration_look + MINUTE)

    (peer,) = evaluator.novelty.state.history[peer_key]
    assert peer.detected_at == duration_look
    assert evaluator.novelty.observed_duration(peer, duration_look) == 4
    assert routine.detected_at == duration_look
    assert verdicts[routine.key] == prior
    assert (
        evaluator.novelty.judge_duration(routine, 60, duration_look).pooled_rate > prior.pooled_rate
    )


def test_new_failure_mode_opens_only_after_crossing_the_standalone_threshold() -> None:
    weak_at = T0 + 3 * MINUTE
    detected_at = T0 + 5 * MINUTE
    issue = Episode(
        SeriesKey(PROJECT, "prod", Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, "PRIVATE-42"),
        ChangeType.NEW_FAILURE_MODE,
        T0,
        actual=60.0,
        expected=60.0,
        confidence=0.9,
        detected_at=detected_at,
    )
    weak = issue.replace(actual=10.0, confidence=0.5, detected_at=weak_at)
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    assert not evaluator.advance(rows=[], shapes={}, start=T0, end=detected_at, new_issues=[weak])
    # The weak crossing was seen but did not open.
    assert len(evaluator.state.known_issues) == 1
    (opened,) = evaluator.advance(
        rows=[],
        shapes={},
        start=detected_at,
        end=detected_at + MINUTE,
        new_issues=[weak, issue, issue],
    )
    assert opened.timestamp == detected_at
    assert not opened.is_resolved
    assert opened.evidence["dimension_value"] == "PRIVATE-42"
    assert issue.ended_at is None


def test_first_qualification_pins_the_owner_through_reroot_and_merge() -> None:
    selected = Episode(
        SeriesKey(PROJECT, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/private"),
        ChangeType.SLOWDOWN,
        T0,
        actual=700.0,
        expected=40.0,
        confidence=0.9,
    )
    other = Episode(
        SeriesKey(93, "staging", Signal.ERRORS, Metric.COUNT_UNIQUE_USER),
        ChangeType.SPIKE,
        T0,
        actual=50.0,
        expected=1.0,
        confidence=0.9,
    )
    anomaly = Anomaly(
        AnomalyKey("stable-anomaly"), T0, root=selected, last_activity=T0, localization=""
    )
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT, 93))
    record = evaluator.decision_log.record
    assert not record([AnomalyAction(T0, "open", anomaly, root=selected)])

    (opened,) = record(
        [AnomalyAction(T0 + MINUTE, "join", anomaly, root=selected, independent_count=2)]
    )
    assert opened.urgency == Urgency.LOW
    assert opened.project_id == 42
    assert opened.env == "prod"
    assert opened.evidence == {
        "signal": "endpoints",
        "change_type": "slowdown",
        "started_at": T0.isoformat(),
        "actual": 700.0,
        "expected": 40.0,
        "confidence": 0.9,
        "metric": "p95",
        "dimension_value": "/private",
        "series": {
            "dataset": "spans",
            "aggregate": "p95(span.duration)",
            "query": "is_transaction:true",
            "group_by": "transaction",
        },
    }

    anomaly.urgency = Urgency.HIGH
    (updated,) = record(
        [AnomalyAction(T0 + 2 * MINUTE, "urgency", anomaly, root=other, independent_count=2)]
    )
    assert updated == replace(opened, timestamp=T0 + 2 * MINUTE, urgency=Urgency.HIGH)
    (resolved,) = record(
        [
            AnomalyAction(
                T0 + 3 * MINUTE,
                "close",
                anomaly,
                root=other,
                merged_into=AnomalyKey("other-project-anomaly"),
            )
        ]
    )
    assert resolved == replace(updated, timestamp=T0 + 3 * MINUTE, is_resolved=True)


def _endpoint(name: str, *, project: int = PROJECT, issue_ids: tuple[int, ...] = ()) -> Episode:
    return Episode(
        SeriesKey(project, "prod", Signal.ENDPOINTS, Metric.FAILURE_RATE, name),
        ChangeType.SPIKE,
        T0,
        actual=0.2,
        expected=0.01,
        confidence=0.9,
        issue_ids=issue_ids,
    )


def test_first_decision_carries_the_largest_unusual_related_changes() -> None:
    root = _endpoint("/root", issue_ids=(7,))
    routine = _endpoint("/routine")
    alias = _endpoint("/alias")
    # A drop to a tenth is as large as a tenfold rise.
    ratios = {"/x2": 2.0, "/x3": 3.0, "/x4": 4.0, "/x5": 5.0, "/x6": 6.0, "/x7": 7.0, "/drop": 0.1}
    unusual = {name: _endpoint(name, project=93, issue_ids=(8,)) for name in ratios}
    anomaly = Anomaly(AnomalyKey("anomaly"), T0, root=root, last_activity=T0, localization="")
    anomaly.members = {
        episode_key(root): MemberState(root, 20.0),
        episode_key(routine): MemberState(routine, 50.0, routine=True),
        episode_key(alias): MemberState(alias, 90.0, alias_parent=episode_key(root)),
        **{episode_key(e): MemberState(e, ratios[name]) for name, e in unusual.items()},
    }
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT, 93))

    (opened,) = evaluator.decision_log.record(
        [AnomalyAction(T0, "open", anomaly, root=root, independent_count=2)]
    )

    root_project, other_project = opened.project_evidence
    other_changes = [entry[1] for entry in other_project["changes_by_class"].values() if entry]
    assert [change["dimension_value"] for change in other_changes] == [
        "/drop",
        "/x7",
        "/x6",
        "/x5",
        "/x4",
        "/x3",
    ]
    assert opened.related_count == 8
    assert other_project["issue_ids"] == [8]
    assert root_project["issue_ids"] == [7]
    [support] = [entry[1] for entry in root_project["changes_by_class"].values() if entry]
    assert support["novelty"] == "routine"
    first = other_changes[0]
    assert (first["project_id"], first["environment"], first["novelty"]) == (93, "prod", "unusual")


def test_related_changes_skip_the_aliased_root_class() -> None:
    representative, root, other = _endpoint("/a"), _endpoint("/b"), _endpoint("/c")
    routine = _endpoint("/background")
    assert episode_key(representative) < episode_key(root)
    anomaly = Anomaly(AnomalyKey("anomaly"), T0, root=root, last_activity=T0, localization="")
    anomaly.members = {
        episode_key(representative): MemberState(representative, 9.0),
        episode_key(root): MemberState(root, 5.0, alias_parent=episode_key(representative)),
        episode_key(routine): MemberState(routine, 10.0, routine=True),
        episode_key(other): MemberState(other, 2.0, alias_parent=episode_key(routine)),
    }
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))

    (opened,) = evaluator.decision_log.record(
        [AnomalyAction(T0, "open", anomaly, root=root, independent_count=2)]
    )

    (project,) = opened.project_evidence
    [candidate] = project["changes_by_class"].values()
    assert candidate is not None
    assert candidate[1]["dimension_value"] == "/c"
    assert candidate[1]["novelty"] == "unusual"
    assert opened.related_count == 1


def _new_issue(
    lead: str, *, detected_at: datetime | None = None, project: int = PROJECT
) -> Episode:
    return Episode(
        SeriesKey(project, "prod", Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, lead),
        ChangeType.NEW_FAILURE_MODE,
        T0,
        actual=60.0,
        expected=10.0,
        confidence=0.9,
        detected_at=detected_at,
    )


def test_routine_error_promoted_by_a_new_issue_carries_its_issue_ids() -> None:
    key = SeriesKey(PROJECT, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
    error = Episode(key, ChangeType.SPIKE, T0, actual=0.2, expected=0.1, confidence=0.9)
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT, PROJECT + 1))
    evaluator.state.admission.routine[episode_key(error)] = error
    evaluator.correlator.step(T0, [("routine", error)])

    # None of these issues reached the standalone threshold. Two vouch for this spike.
    first = _new_issue("1").replace(actual=2, issue_ids=(1, 2))
    second = _new_issue("2").replace(actual=2, issue_ids=(2, 3))
    other_project = _new_issue("4", project=PROJECT + 1).replace(actual=2, issue_ids=(4,))
    earlier = _new_issue("5").replace(
        actual=2, issue_ids=(5,), start=T0 - 31 * MINUTE, detected_at=T0
    )
    (opened,) = evaluator.advance(
        rows=[],
        shapes={},
        start=T0,
        end=T0 + MINUTE,
        new_issues=[first, second, other_project, earlier],
    )

    (project,) = opened.project_evidence
    assert opened.evidence["signal"] == Signal.ERROR_RATE
    assert project["issue_ids"] == [1, 2, 3]
    assert error.issue_ids == ()  # The spike still has no direct issue match for correlation.


def test_cold_start_does_not_publish_an_anomaly_that_closes_on_the_boundary() -> None:
    failure = _new_issue("42")
    closes_at = T0 + timedelta(minutes=45)

    # Active just before the boundary, so a cold start there publishes it.
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    (active,) = evaluator.advance(
        rows=[], shapes={}, start=closes_at - MINUTE, end=closes_at, new_issues=[failure]
    )
    assert active.timestamp == closes_at - MINUTE
    assert not active.is_resolved
    assert evaluator.state.published[active.group_key] == active

    assert not evaluate_org(
        rows=[],
        shapes={},
        start=closes_at,
        end=closes_at + MINUTE,
        footprints=NoFootprints(),
        projects=(PROJECT,),
        new_issues=[failure.replace()],
    )


def test_resumed_evaluator_runs_late_issue_lifetimes_from_availability() -> None:
    expired = _new_issue("1", detected_at=T0 + 10 * MINUTE)
    live = _new_issue("2", detected_at=T0 + 45 * MINUTE)
    resume = T0 + 60 * MINUTE
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    assert not evaluator.advance(rows=[], shapes={}, start=T0, end=resume)

    (opened,) = evaluator.advance(
        rows=[], shapes={}, start=resume, end=resume + MINUTE, new_issues=[expired, live]
    )
    assert opened.timestamp == resume
    assert not opened.is_resolved
    # The expired issue is context only; the live one keeps the rest of its lifetime.
    assert [issue.key for issue in evaluator.state.known_issues] == [expired.key, live.key]
    assert evaluator.state.known_issues[0].ended_at == T0 + 40 * MINUTE
    assert [(ts, issue.key) for ts, issue in evaluator.state.point_closes] == [
        (T0 + 75 * MINUTE, live.key)
    ]


def test_dropped_projects_stop_being_evaluated() -> None:
    other = PROJECT + 1
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT, other))
    assert not evaluator.drop_projects({PROJECT}, T0)
    assert not evaluator.advance(
        rows=[],
        shapes={},
        start=T0,
        end=T0 + MINUTE,
        new_issues=[_new_issue("1", project=other)],
    )
    assert not evaluator.state.known_issues


def test_shape_support_keeps_shapes_of_open_totals_and_slices() -> None:
    total = SeriesKey(PROJECT, "prod", Signal.ERRORS, Metric.COUNT)
    endpoint = SeriesKey(PROJECT, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/a")
    idle = endpoint._replace(dim_value="/b")
    shape = SeriesShape(T0, 1.0, bytes(48))
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    series_states = evaluator.deviations.state.series_states
    for key in (total, endpoint):
        series_states[key] = SeriesState(
            active_episode=Episode(key, ChangeType.SPIKE, T0, 2.0, 1.0, 0.9),
            frozen_baseline=FrozenBaseline(level=1.0, sigma=0.1, point_count=60),
        )
    series_states[idle] = SeriesState()
    evaluator.shapes.update(dict.fromkeys((total, endpoint, idle), shape))

    assert evaluator.shape_support() == {total: shape, endpoint: shape}


def test_simultaneous_episodes_do_not_change_each_others_prior() -> None:
    left_key = SeriesKey(PROJECT, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/left")
    right_key = left_key._replace(dim_value="/right")
    episode_start = T0 + timedelta(hours=12)
    episode = Episode(left_key, ChangeType.SLOWDOWN, episode_start, 40.0, 20.0, 0.9)
    peer = episode.replace(key=right_key)
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    for offset in range(720):
        minute = T0 + offset * MINUTE
        evaluator.novelty.observe(left_key, minute)
        evaluator.novelty.observe(right_key, minute)
    earlier = episode.replace(start=T0 + MINUTE)
    evaluator.novelty.record(earlier)
    prior = evaluator.novelty.judge(episode, 1.0, episode_start)

    # Drive the production minute step with both endpoints opening in the same minute.
    with (
        patch.object(
            evaluator,
            "_evaluate_measurements",
            lambda minute, rows: [("open", peer), ("open", episode)],
        ),
        _recorded_verdicts(evaluator.novelty, "judge") as verdicts,
    ):
        evaluator._step(episode_start, [])

    assert verdicts[left_key] == prior
    # Both opens are recorded, but only after judging.
    assert evaluator.novelty.state.history[left_key] == [earlier, episode]
    assert evaluator.novelty.state.history[right_key] == [peer]


def test_healthy_measurements_restore_latency_detection() -> None:
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,))
    key = SeriesKey(PROJECT, "prod", Signal.OUTBOUND_DB, Metric.P95_DURATION, "primary")
    # Empty latency percentiles for 70 minutes, then healthy ones.
    rows = _key_latency_rows(key, [0.0] * 70 + [100.0] * 110, 100.0)
    middle = T0 + 61 * MINUTE
    evaluator.advance(rows=rows, shapes={}, start=T0, end=middle)
    assert key in evaluator.deviations.state.excluded_series

    evaluator.advance(rows=rows, shapes={}, start=middle, end=T0 + 121 * MINUTE)
    assert key not in evaluator.deviations.state.excluded_series
    assert key in evaluator.deviations.state.watched_rules


def _error_step_rows() -> list[SeriesRow]:
    # A sustained 1.45x error increase: large enough for a change point, not a 1.5x spike.
    rows = []
    for i in range(250):
        errors = 145.0 if 140 <= i < 205 else 100.0
        for signal, metric, value in (
            (Signal.REQUESTS, Metric.COUNT, 10000.0),
            (Signal.REQUESTS, Metric.COUNT_SAMPLE, 5000.0),
            (Signal.ERRORS, Metric.COUNT, errors),
        ):
            rows.append(
                SeriesRow(T0 + i * MINUTE, SeriesKey(PROJECT, "prod", signal, metric), value)
            )
    return rows


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param(
            EvaluatorConfig(),
            [(False, ChangeType.CHANGE_POINT), (True, ChangeType.CHANGE_POINT)],
            id="default",
        ),
        pytest.param(EvaluatorConfig(rate_shifts=False), [], id="rate-shifts-disabled"),
    ],
)
def test_rate_shift_config_gates_change_points(
    config: EvaluatorConfig, expected: list[tuple[bool, ChangeType]]
) -> None:
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,), config=config)
    decisions = evaluator.advance(
        rows=_error_step_rows(), shapes={}, start=T0, end=T0 + 250 * MINUTE
    )

    assert [
        (decision.is_resolved, decision.evidence["change_type"]) for decision in decisions
    ] == expected


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param(EvaluatorConfig(), [], id="default"),
        pytest.param(EvaluatorConfig(novelty_admission=False), [False], id="admission-disabled"),
    ],
)
def test_novelty_admission_config_gates_routine_episodes(
    config: EvaluatorConfig, expected: list[bool]
) -> None:
    start = T0 + 480 * MINUTE
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT,), config=config)
    decisions = evaluator.advance(
        rows=_routine_slowdown_rows(), shapes={}, start=start, end=start + 60 * MINUTE
    )

    assert [decision.is_resolved for decision in decisions] == expected


@pytest.mark.parametrize(
    ("config", "learned"),
    [
        pytest.param(EvaluatorConfig(), True, id="default"),
        pytest.param(EvaluatorConfig(shared_dependencies=False), False, id="sharing-disabled"),
    ],
)
def test_shared_dependency_config_gates_midnight_learning(
    config: EvaluatorConfig, learned: bool
) -> None:
    midnight = datetime(2020, 11, 5, tzinfo=UTC)
    primary = SeriesKey(PROJECT, "prod", Signal.OUTBOUND_DB, Metric.P95_DURATION, "orders")
    replica = primary._replace(project_id=PROJECT + 1)
    evaluator = OrgEvaluator(NoFootprints(), projects=(PROJECT, replica.project_id), config=config)
    minute = midnight - timedelta(days=3)
    while minute < midnight:
        evaluator.novelty.observe(primary, minute)
        evaluator.novelty.observe(replica, minute)
        minute += MINUTE
    # Both slices slow down together at three unrelated times of day.
    for day in range(3):
        onset = midnight - timedelta(days=3) + timedelta(hours=9 * day + 2, minutes=7 * day)
        for key in (primary, replica):
            episode = Episode(key, ChangeType.SLOWDOWN, onset, 450.0, 30.0, 0.9)
            episode.ended_at = onset + 10 * MINUTE
            evaluator.novelty.record(episode)

    evaluator.advance(rows=[], shapes={}, start=midnight - MINUTE, end=midnight + MINUTE)

    assert (evaluator.correlator.shared.evidence_for(primary, replica) is not None) is learned
