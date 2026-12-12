from datetime import timedelta
from unittest import mock

import pytest

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    EpisodeAction,
    Metric,
    Minute,
    Promotion,
    SeriesKey,
    SeriesRow,
    Signal,
    episode_key,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.deviations import (
    DeviationTracker,
    DeviationTrackerConfig,
    DeviationTrackerState,
)
from sentry.anomaly_detection.evaluation.novelty import Novelty
from sentry.anomaly_detection.evaluation.organization import OrgEvaluator
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTracker
from sentry.anomaly_detection.evaluation.series import MinuteSeries, samples_key
from tests.sentry.anomaly_detection.test_helpers import NoFootprints

START = utc_minute(2024, 1, 8, 12)
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
ERRORS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT)
LATENCY = SeriesKey(1, "prod", Signal.OUTBOUND_DB, Metric.P95_DURATION, "catalog-db")
FAILURES = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.FAILURE_RATE, "/api/task")


def minute(i: int) -> Minute:
    return START + timedelta(minutes=i)


def points(start: int, end: int, value: float | None) -> MinuteSeries:
    return dict.fromkeys((minute(i) for i in range(start, end)), value)


class MeasurementStream:
    def __init__(
        self,
        series: dict[SeriesKey, MinuteSeries],
        baseline: Baseline,
        config: DeviationTrackerConfig | None = None,
    ) -> None:
        self.series = series
        prior = {
            key: retained
            for key, values in series.items()
            if (retained := {ts: value for ts, value in values.items() if ts < START})
        }
        self.evaluator = OrgEvaluator(NoFootprints(), projects=(1,))
        self.evaluator.series.update(prior)
        self.evaluator.deviations = DeviationTracker(self.evaluator.series, baseline, config)
        self.evaluator.rate_shifts = RateShiftTracker(self.evaluator.series, baseline)
        self.deviations = self.evaluator.deviations
        self.change_points = self.evaluator.rate_shifts

    def step(self, ts: Minute) -> list[EpisodeAction]:
        rows = [
            SeriesRow(
                ts,
                SeriesKey(key.project_id, key.env, key.signal, key.metric, key.dim_value),
                values[ts],
            )
            for key, values in self.series.items()
            if ts in values
        ]
        return self.evaluator._evaluate_measurements(ts, rows)


def step(det: MeasurementStream, start: int, end: int) -> list[EpisodeAction]:
    """Lifecycle actions over [start, end), without updates."""
    return [
        action for i in range(start, end) for action in det.step(minute(i)) if action[0] != "update"
    ]


@pytest.mark.parametrize(("value", "change"), [(100.0, ChangeType.DROP), (0.0, ChangeType.SILENCE)])
def test_request_drop_requires_eight_minutes(value: float, change: ChangeType) -> None:
    series = {
        REQUESTS: points(0, 60, 1000.0) | points(60, 75, value),
        samples_key(REQUESTS): points(0, 60, 100.0) | points(60, 75, value / 10),
    }
    det = MeasurementStream(series, Baseline({}))
    assert step(det, 0, 67) == []
    [(action, episode)] = det.step(minute(67))
    assert (action, episode.change_type) == ("open", change)
    assert (episode.start, episode.detected_at) == (minute(60), minute(67))


def test_missing_requests_do_not_open_a_silence() -> None:
    det = MeasurementStream({REQUESTS: points(0, 60, 1000.0)}, Baseline({}))
    assert step(det, 0, 120) == []


def test_errors_only_spike_uses_first_flagged_minute() -> None:
    # Seed the full baseline so warmup does not temporarily make this a sparse series.
    series = {ERRORS: points(-60, 64, 5.0) | {minute(i): 90.0 for i in (60, 61, 63)}}
    det = MeasurementStream(series, Baseline({}))
    [(action, episode)] = step(det, 0, 64)
    assert (action, episode.change_type) == ("open", ChangeType.SPIKE)
    assert (episode.start, episode.detected_at) == (minute(60), minute(63))
    assert episode.expected == 5.0


def test_slowdown_requires_sampled_spans_not_extrapolated_volume() -> None:
    extrapolated = SeriesKey(1, "prod", Signal.OUTBOUND_DB, Metric.COUNT, "catalog-db")
    series = {
        LATENCY: points(0, 60, 20.0) | points(60, 120, 300.0),
        samples_key(LATENCY): points(0, 120, 1.0),
        extrapolated: points(0, 120, 100_000.0),
    }
    assert step(MeasurementStream(series, Baseline({})), 0, 120) == []


def test_frozen_baseline_survives_missing_support_and_closes_on_recovery_only() -> None:
    series = {
        LATENCY: points(0, 60, 20.0) | points(60, 65, 100.0) | points(95, 125, 20.0),
        samples_key(LATENCY): points(0, 65, 100.0) | points(95, 115, 1.0) | points(115, 125, 100.0),
    }
    det = MeasurementStream(series, Baseline({}))
    [(action, episode)] = step(det, 0, 63)
    assert (action, episode.change_type) == ("open", ChangeType.SLOWDOWN)
    assert (episode.start, episode.detected_at) == (minute(60), minute(62))
    for ts in points(0, 60, 20.0):
        del det.deviations.series[LATENCY][ts]
    assert step(det, 63, 125) == []
    series[LATENCY].update(points(125, 127, 20.0))
    series[samples_key(LATENCY)].update(points(125, 127, 100.0))
    [(closed, ended)] = step(det, 125, 127)
    assert (closed, episode_key(ended)) == ("close", episode_key(episode))
    assert ended.ended_at == minute(126)


def test_excluded_latency_can_recover_but_cannot_reopen_between_quality_checks() -> None:
    detector = MeasurementStream(
        {
            LATENCY: points(0, 60, 30.0)
            | points(60, 111, 0.0)
            | points(117, 120, 300.0)
            | points(120, 130, 0.0)
            | points(130, 136, 300.0),
            samples_key(LATENCY): points(0, 136, 100.0),
        },
        Baseline({}),
    )
    [(action, episode)] = step(detector, 0, 120)
    assert action == "open"
    assert episode.start == minute(117)

    # The hourly quality check sees mostly zeros but keeps the active episode.
    [(closed, ended)] = step(detector, 120, 130)
    assert (closed, episode_key(ended)) == ("close", episode_key(episode))
    assert ended.ended_at == minute(129)
    assert LATENCY in detector.deviations.state.excluded_series

    assert step(detector, 130, 136) == []


def test_bursts_pause_escalate_and_recover_as_one_episode() -> None:
    series = {
        LATENCY: points(0, 60, 20.0)
        | points(60, 65, 100.0)
        | points(65, 70, 20.0)
        | points(70, 75, 400.0)
        | points(75, 100, 20.0),
        samples_key(LATENCY): points(0, 100, 100.0),
    }
    det = MeasurementStream(series, Baseline({}))
    (opened, episode), (escalated, escalation), (closed, ended) = step(det, 0, 100)
    assert (opened, escalated, closed) == ("open", "escalate", "close")
    assert episode_key(episode) == episode_key(escalation) == episode_key(ended)
    assert episode.start == minute(60)
    assert ended.expected == 20.0
    assert ended.actual == 400.0
    assert ended.escalations[0][0] == minute(70)
    assert ended.ended_at == minute(86)


def test_post_recovery_recurrence_still_uses_pre_episode_level() -> None:
    series = {
        LATENCY: points(0, 60, 20.0)
        | points(60, 120, 300.0)
        | points(120, 142, 20.0)
        | points(142, 155, 300.0),
        samples_key(LATENCY): points(0, 155, 100.0),
    }
    opened, closed, reopened = step(MeasurementStream(series, Baseline({})), 0, 155)
    assert (opened[0], closed[0], reopened[0]) == ("open", "close", "open")
    assert episode_key(closed[1]) == episode_key(opened[1])
    assert reopened[1].start == minute(142)
    assert reopened[1].expected == 20.0


def test_chronic_rollover_is_not_recovery() -> None:
    series = {
        LATENCY: points(0, 60, 20.0) | points(60, 130, 300.0),
        samples_key(LATENCY): points(0, 130, 100.0),
    }
    det = MeasurementStream(series, Baseline({}), DeviationTrackerConfig(chronic_expiry_hours=1))
    [(opened, episode), (expired, rollover)] = step(det, 0, 130)
    assert (opened, expired) == ("open", "expire")
    assert episode_key(rollover) == episode_key(episode)
    assert rollover.ended_at == minute(120)


def test_sparse_failures_accumulate_evidence_and_recover() -> None:
    series = {
        FAILURES: points(0, 150, 0.0) | points(150, 190, 1.0) | points(190, 340, 0.0),
        samples_key(FAILURES): points(0, 340, 1.0),
    }
    stream = MeasurementStream(series, Baseline({}))
    [(action, episode)] = step(stream, 0, 190)
    assert action == "open"
    assert episode.start == minute(150)
    assert episode.detected_at is not None and episode.detected_at <= minute(170)
    assert stream.deviations.state.series_states[FAILURES].active_window_minutes == 60
    [(closed, ended)] = step(stream, 190, 340)
    assert (closed, episode_key(ended)) == ("close", episode_key(episode))
    assert ended.ended_at is not None and ended.ended_at >= minute(190)


def test_minute_opened_failure_spike_can_recover_on_pooled_samples() -> None:
    detector = MeasurementStream(
        {
            FAILURES: points(0, 60, 0.0) | points(60, 63, 1.0) | points(63, 180, 0.0),
            samples_key(FAILURES): points(0, 63, 100.0) | points(63, 180, 1.0),
        },
        Baseline({}),
    )
    [(opened, episode)] = step(detector, 0, 63)
    assert opened == "open"
    assert detector.deviations.state.series_states[FAILURES].active_window_minutes is None
    assert step(detector, 63, 75) == []
    [(closed, ended)] = step(detector, 75, 180)
    assert (closed, episode_key(ended)) == ("close", episode_key(episode))


def test_pooled_recovery_does_not_replace_peak_with_unsupported_minute() -> None:
    detector = MeasurementStream(
        {
            FAILURES: points(0, 60, 0.0) | points(60, 63, 6 / 50) | points(63, 64, 1.0),
            samples_key(FAILURES): points(0, 63, 50.0) | points(63, 64, 1.0),
        },
        Baseline({}),
    )
    [(action, episode)] = step(detector, 0, 63)
    assert action == "open"
    assert episode.actual == 6 / 50
    peak = (episode.actual, episode.expected, episode.peak_ratio, episode.confidence)

    # The trailing window has enough volume to hold the spike, but this minute
    # has only one trial and is not eligible to replace the peak measurement.
    assert step(detector, 63, 64) == []
    assert detector.deviations.state.series_states[FAILURES].active_episode is episode
    assert (episode.actual, episode.expected, episode.peak_ratio, episode.confidence) == peak


def test_sparse_failure_spike_does_not_learn_degraded_rate_as_recovery() -> None:
    detector = MeasurementStream(
        {
            FAILURES: points(0, 150, 0.0) | {minute(i): float(i % 4 != 0) for i in range(150, 400)},
            samples_key(FAILURES): points(0, 400, 1.0),
        },
        Baseline({}),
    )
    actions = step(detector, 0, 400)
    assert actions[0][0] == "open"
    assert all(action != "close" for action, _ in actions)
    active = detector.deviations.state.series_states[FAILURES].active_episode
    assert active is not None and episode_key(active) == episode_key(actions[0][1])


def test_window_spike_reports_pooled_rate_on_a_healthy_minute() -> None:
    detector = MeasurementStream(
        {
            FAILURES: points(0, 240, 0.0) | points(152, 159, 1.0) | points(160, 161, 1.0),
            samples_key(FAILURES): points(0, 240, 1.0),
        },
        Baseline({}),
        DeviationTrackerConfig(count_window_minutes=(60,), window_open_max_p=0.02),
    )
    actions = step(detector, 0, 160)
    [(action, episode)] = actions
    assert action == "open"
    assert episode.detected_at == minute(159)
    assert episode.actual == pytest.approx(7 / 60)
    assert 0 < episode.expected < episode.actual

    assert step(detector, 160, 161) == []
    active = detector.deviations.state.series_states[FAILURES].active_episode
    assert active is not None and active.actual == pytest.approx(8 / 60)


def test_occasional_sparse_failure_is_not_a_spike() -> None:
    series = {
        FAILURES: points(0, 340, 0.0) | {minute(152): 1.0, minute(190): 1.0},
        samples_key(FAILURES): points(0, 340, 1.0),
    }
    assert step(MeasurementStream(series, Baseline({})), 0, 340) == []


def test_routine_failure_bursts_are_not_spikes_but_a_sustained_increase_is() -> None:
    # Three minutes in ten fail at 10%: the median is zero, so the level is pooled at 3%.
    failures = {minute(i): 0.1 if i % 10 < 3 else 0.0 for i in range(240)}
    series = {
        FAILURES: failures | points(240, 250, 1.0),
        samples_key(FAILURES): points(0, 250, 100.0),
    }
    detector = MeasurementStream(series, Baseline({}))
    assert step(detector, 0, 240) == []
    [(action, episode)] = step(detector, 240, 250)
    assert action == "open"
    assert episode.start == minute(240)
    assert episode.expected == pytest.approx(0.03, rel=0.1)


def test_sparse_error_count_window_opens_below_per_minute_excess() -> None:
    # Two errors per minute cannot pass the five-event gate; their sum can.
    series = {ERRORS: points(0, 300, 0.0) | points(300, 330, 2.0)}
    stream = MeasurementStream(series, Baseline({}))
    [(action, episode)] = step(stream, 0, 330)
    assert (action, episode.change_type) == ("open", ChangeType.SPIKE)
    assert episode.start == minute(300)
    assert episode.detected_at is not None and episode.detected_at < minute(330)
    assert stream.deviations.state.series_states[ERRORS].active_window_minutes == 60


def test_refresh_adds_new_series_without_resetting_existing_state() -> None:
    series = {ERRORS: points(0, 60, 5.0)}
    det = DeviationTracker(
        series, Baseline({}), state=DeviationTrackerState(excluded_series={LATENCY: "unsupported"})
    )
    error_state = det.state.series_states[ERRORS]
    series[LATENCY] = points(0, 60, 20.0)
    series[REQUESTS] = points(0, 60, 1000.0)
    assert det.refresh() == 1
    assert det.state.series_states[ERRORS] is error_state
    assert set(det.state.watched_rules) == {ERRORS, REQUESTS}
    assert det.refresh() == 0

    # A raw-errors series watched before traffic arrives must not open once requests exist.
    series = {ERRORS: points(-60, 70, 5.0) | points(65, 70, 100.0)}
    stream = MeasurementStream(series, Baseline({}))
    assert step(stream, 0, 60) == []
    series[REQUESTS] = points(60, 70, 1000.0)
    assert step(stream, 60, 70) == []
    assert ERRORS in stream.deviations.state.watched_rules
    assert stream.deviations.state.series_states[ERRORS].active_episode is None


def test_raw_error_episode_can_close_after_requests_arrive() -> None:
    series = {ERRORS: points(-60, 60, 5.0) | points(60, 63, 100.0) | points(63, 100, 5.0)}
    detector = MeasurementStream(series, Baseline({}))
    [(opened, episode)] = step(detector, 0, 63)
    assert opened == "open"
    series[REQUESTS] = points(63, 100, 1000.0)
    [(closed, ended)] = step(detector, 63, 100)
    assert (closed, episode_key(ended)) == ("close", episode_key(episode))


def test_unusual_escalation_promotes_routine_episode() -> None:
    key = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/checkout")
    episode = Episode(
        key,
        ChangeType.SLOWDOWN,
        minute(0),
        40,
        10,
        0.9,
        detected_at=minute(0),
        open_ratio=4,
        escalations=[(minute(5), 12.0)],
    )
    evaluator = OrgEvaluator(NoFootprints(), projects=(1,))
    evaluator.state.admission.routine[episode_key(episode)] = episode

    with mock.patch.object(Novelty, "judge", return_value=mock.Mock(unusual=True)):
        actions, promotions = evaluator.admission.judge(minute(6), [("escalate", episode)])

    assert actions == [("open", episode)]
    assert promotions == {episode_key(episode): Promotion(minute(6), 12.0, minute(5))}
    assert not evaluator.state.admission.routine
    # The episode keeps what its detector reported.
    assert (episode.open_ratio, episode.detected_at) == (4, minute(0))


def test_admission_refresh_replaces_routine_and_harm_snapshots() -> None:
    errors = Episode(ERRORS, ChangeType.SPIKE, minute(0), 40, 10, 0.9)
    evaluator = OrgEvaluator(NoFootprints(), projects=(1,))
    evaluator.state.admission.routine[episode_key(errors)] = errors
    evaluator.admission.note_harm([errors])

    ended = errors.replace(ended_at=minute(9))
    evaluator.admission.refresh(ended)

    assert evaluator.state.admission.routine[episode_key(errors)] is ended
    ((harm,),) = evaluator.state.admission.harm.values()
    assert harm is ended
