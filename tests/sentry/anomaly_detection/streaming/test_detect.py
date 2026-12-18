from collections.abc import Iterable
from datetime import timedelta
from unittest import mock

import pytest
from arroyo.backends.kafka import KafkaPayload
from arroyo.backends.local.backend import LocalBroker
from arroyo.backends.local.storages.memory import MemoryMessageStorage
from arroyo.types import BrokerValue, Message, Partition, Topic
from arroyo.utils.clock import MockedClock

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Signal,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.organization import OrgEvaluator
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTrackerConfig
from sentry.anomaly_detection.streaming.aggregate import ProjectBucket, SeriesMessage
from sentry.anomaly_detection.streaming.consumers import DetectEpisodes
from sentry.anomaly_detection.streaming.detect import (
    Detectors,
    DetectorState,
    fake_organization_id,
    minute_rows,
    rate_shift_window_minutes,
)
from sentry.anomaly_detection.streaming.episodes import EpisodeEvent, EpisodeMessage
from sentry.anomaly_detection.streaming.history import HistoryState, SeriesWindow
from sentry.anomaly_detection.streaming.observation import Progress, Source

START = utc_minute(2024, 1, 8, 12)
START_MS = int(START.timestamp()) * 1000
MINUTE = timedelta(minutes=1)
MINUTE_MS = 60_000
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
REQUEST_SAMPLES = REQUESTS._replace(metric=Metric.COUNT_SAMPLE)
ERRORS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT)
FAILED = SeriesKey(1, "prod", Signal.FAILED_REQUESTS, Metric.COUNT)
ERROR_RATE = SeriesKey(1, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
CHECKOUT = SeriesKey(1, "prod", Signal.ENDPOINTS, Metric.COUNT, "/checkout")
CHECKOUT_SAMPLES = CHECKOUT._replace(metric=Metric.COUNT_SAMPLE)
CHECKOUT_FAILURES = CHECKOUT._replace(metric=Metric.FAILURE_RATE)
CONFIG = RateShiftTrackerConfig()
WINDOW = rate_shift_window_minutes(CONFIG)

type Values = dict[SeriesKey, float]


def _traffic(
    requests: float = 1000.0, errors: float = 20.0, checkout_failures: float = 1 / 64
) -> Values:
    values = {REQUESTS: requests, REQUEST_SAMPLES: requests}
    values |= {CHECKOUT: 128.0, CHECKOUT_SAMPLES: 128.0, CHECKOUT_FAILURES: checkout_failures}
    return values | ({ERRORS: errors} if errors else {})


# A spike, a failing endpoint, a rise too small to be a spike, then silence.
TIMELINE = (
    [_traffic()] * 60
    + [_traffic(errors=200.0)] * 10
    + [_traffic()] * 30
    + [_traffic(checkout_failures=0.5)] * 15
    + [_traffic()] * 85
    + [_traffic(errors=28.0)] * 60
    + [_traffic()] * 40
    + [{}] * 20
    + [_traffic()] * 40
)


def _minute(index: int) -> Minute:
    return Minute(START + index * MINUTE)


def _progress(minute: int) -> SeriesMessage:
    return SeriesMessage(
        progress=Progress(
            source=Source(topic="obs", partition=0),
            through_ms=START_MS + minute * MINUTE_MS,
            source_partitions=1,
        )
    )


def _messages(
    timeline: list[Values], buckets_per_minute: int = 1, progress_every: int = 1
) -> list[SeriesMessage]:
    messages = [_progress(0)]
    for minute, values in enumerate(timeline):
        for index in range(buckets_per_minute if values else 0):
            bucket = ProjectBucket(
                project_id=1,
                start=_minute(minute) + index * MINUTE / buckets_per_minute,
                width_ms=MINUTE_MS // buckets_per_minute,
                values=[
                    (key, value / buckets_per_minute if key.metric.is_count else value)
                    for key, value in values.items()
                ],
            )
            messages.append(SeriesMessage(bucket=bucket))
        if (minute + 1) % progress_every == 0:
            messages.append(_progress(minute + 1))
    return messages


def _state() -> DetectorState:
    state = DetectorState(history=HistoryState(window_ms=WINDOW * MINUTE_MS, source_topics=["obs"]))
    state.assign({0: 0})
    return state


def _feed(
    state: DetectorState, messages: Iterable[tuple[int, SeriesMessage]]
) -> list[EpisodeEvent]:
    events = []
    for offset, message in messages:
        if message.bucket is not None:
            state.history.partitions[0].apply_bucket(offset, message.bucket)
        elif message.progress is not None:
            if state.history.partitions[0].apply_progress(offset, message.progress):
                events.extend(state.advance(0, CONFIG))
    return events


def _run(timeline: list[Values]) -> list[EpisodeEvent]:
    return _feed(_state(), enumerate(_messages(timeline)))


def _summary(events: list[EpisodeEvent]) -> list[tuple[str, SeriesKey, ChangeType, int]]:
    """Each event's action, series and change type, and the minute its episode started."""
    return [
        (
            event.action,
            event.episode.series_key,
            event.episode.change_type,
            (event.episode.start - START) // MINUTE,
        )
        for event in events
    ]


def test_detects_each_kind_of_episode() -> None:
    assert _summary(_run(TIMELINE)) == [
        ("open", ERROR_RATE, ChangeType.SPIKE, 60),
        ("close", ERROR_RATE, ChangeType.SPIKE, 60),
        ("open", CHECKOUT_FAILURES, ChangeType.SPIKE, 100),
        ("close", CHECKOUT_FAILURES, ChangeType.SPIKE, 100),
        ("open", ERROR_RATE, ChangeType.CHANGE_POINT, 200),
        ("close", ERROR_RATE, ChangeType.CHANGE_POINT, 200),
        ("open", REQUESTS, ChangeType.SILENCE, 300),
        ("close", REQUESTS, ChangeType.SILENCE, 300),
    ]


def test_matches_the_organization_evaluator() -> None:
    # The collector reports zeros where a stream has no message.
    idle: Values = {REQUESTS: 0.0, REQUEST_SAMPLES: 0.0, ERRORS: 0.0, FAILED: 0.0}
    idle |= {CHECKOUT: 0.0, CHECKOUT_SAMPLES: 0.0}
    evaluator = OrgEvaluator(mock.Mock(), projects=[1])
    expected: list[EpisodeEvent] = []
    for index, values in enumerate(TIMELINE):
        minute = _minute(index)
        rows = [SeriesRow(minute, key, value) for key, value in (idle | values).items()]
        expected.extend(
            EpisodeEvent.from_action(fake_organization_id(1), action, minute, episode)
            for action, episode in evaluator._evaluate_measurements(minute, rows)
        )

    assert len(expected) == 8
    assert _run(TIMELINE) == expected


@pytest.mark.parametrize(("buckets_per_minute", "progress_every"), [(4, 1), (1, 90), (4, 90)])
def test_bucket_width_and_watermark_jumps_dont_change_the_episodes(
    buckets_per_minute: int, progress_every: int
) -> None:
    messages = _messages(TIMELINE, buckets_per_minute, progress_every)

    assert _feed(_state(), enumerate(messages)) == _run(TIMELINE)


# Quiet, one flagged minute into a spike, in the spike, after it, in the endpoint's spike, as
# checks count towards the rate shift, while it's open, in its cooldown, and in the silence.
@pytest.mark.parametrize("stop", [40, 61, 66, 85, 110, 222, 240, 290, 315])
def test_restoring_a_dump_and_replaying_matches_an_uninterrupted_run(stop: int) -> None:
    messages = list(enumerate(_messages(TIMELINE)))
    uninterrupted = _state()
    expected = _feed(uninterrupted, messages)

    before = _state()
    split = [message for _, message in messages].index(_progress(stop)) + 1
    events = _feed(before, messages[:split])
    restored = DetectorState.parse_raw(before.json())
    assert restored == before

    low_water = restored.history.partitions[0].low_water()
    assert events + _feed(restored, messages[low_water:]) == expected
    assert restored == uninterrupted


def test_a_services_first_errors_are_judged_against_having_had_none() -> None:
    quiet = _traffic(requests=10.0, errors=0.0)
    failing = _traffic(requests=10.0, errors=5.0)

    events = _run([quiet] * 90 + [failing] * 10)

    assert _summary(events) == [("open", ERROR_RATE, ChangeType.SPIKE, 90)]


def test_silence_outlasting_the_history_stays_open_until_it_expires() -> None:
    state = _state()
    silent_minutes = 24 * 60 + WINDOW
    messages = _messages([_traffic()] * 90 + [{}] * silent_minutes)

    events = _feed(state, enumerate(messages))

    assert _summary(events) == [
        ("open", REQUESTS, ChangeType.SILENCE, 90),
        ("expire", REQUESTS, ChangeType.SILENCE, 90),
    ]
    assert events[1].minute == _minute(90 + 24 * 60)
    assert state.detectors[0] == Detectors()


def test_an_episode_on_a_series_that_goes_idle_expires_with_its_history() -> None:
    gone = {key: value for key, value in _traffic().items() if not key.dim_value}
    failing = _traffic(checkout_failures=0.5)

    events = _run([_traffic()] * 90 + [failing] * 5 + [gone] * (WINDOW + 5))

    assert _summary(events) == [
        ("open", CHECKOUT_FAILURES, ChangeType.SPIKE, 90),
        ("expire", CHECKOUT_FAILURES, ChangeType.SPIKE, 90),
    ]
    assert events[1].minute == _minute(94 + WINDOW)


def test_fake_organizations_are_stable_and_shared_between_projects() -> None:
    organization_ids = [fake_organization_id(project_id) for project_id in range(1, 101)]

    assert organization_ids == [fake_organization_id(project_id) for project_id in range(1, 101)]
    assert len(set(organization_ids)) == 7


def test_minutes_total_counts_and_weight_failure_rates_by_them() -> None:
    windows = [
        SeriesWindow(CHECKOUT, START, 30_000, [None, 1.0, 2.0, 6.0, 0.0, 4.0, 0.0, 0.0]),
        SeriesWindow(
            CHECKOUT_FAILURES, START, 30_000, [None, 1.0, 1.0, 0.5, None, 0.5, None, None]
        ),
    ]

    rows = list(minute_rows(windows))

    assert [row.value for row in rows if row.key == CHECKOUT] == [None, 8.0, 4.0, 0.0]
    assert [row.value for row in rows if row.key == CHECKOUT_FAILURES] == [None, 0.625, 0.5, None]


def test_strategy_produces_episodes_then_progress_and_commits_low_water() -> None:
    buckets, episodes = Topic("ad2-series-buckets"), Topic("ad2-episodes")
    storage: MemoryMessageStorage[KafkaPayload] = MemoryMessageStorage()
    broker = LocalBroker(storage, MockedClock())
    broker.create_topic(episodes, partitions=1)
    commit = mock.Mock()
    state = _state()
    strategy = DetectEpisodes(state, CONFIG, commit, buckets, 1, broker.get_producer(), episodes, 1)

    messages = _messages(TIMELINE)
    for offset, message in enumerate(messages):
        payload = KafkaPayload(None, message.json(exclude_none=True).encode(), [])
        strategy.submit(Message(BrokerValue(payload, Partition(buckets, 0), offset, START)))
    strategy.poll()

    produced: list[KafkaPayload] = []
    while (stored := storage.consume(Partition(episodes, 0), len(produced))) is not None:
        produced.append(stored.payload)
    decoded = [EpisodeMessage.parse_raw(payload.value) for payload in produced]
    events = [(p.key, m.event) for p, m in zip(produced, decoded) if m.event is not None]
    org_id = fake_organization_id(1)
    assert [event for _, event in events] == _run(TIMELINE)
    assert {(key, event.organization_id) for key, event in events} == {
        (str(org_id).encode(), org_id)
    }

    # Progress for a minute follows the episodes it decided.
    opened = next(index for index, message in enumerate(decoded) if message.event is not None)
    progress = decoded[opened + 1].progress
    assert progress is not None
    assert progress.source == Source(topic="ad2-series-buckets", partition=0)
    minute_end = events[0][1].minute + MINUTE
    assert progress.through_ms == int(minute_end.timestamp()) * 1000
    oldest = _minute(len(TIMELINE) - WINDOW)
    low_water = next(
        offset for offset, m in enumerate(messages) if m.bucket and m.bucket.start == oldest
    )
    commit.assert_called_once_with({Partition(buckets, 0): low_water}, force=False)
