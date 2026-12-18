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
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTracker, RateShiftTrackerConfig
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.streaming.aggregate import ProjectBucket, SeriesMessage
from sentry.anomaly_detection.streaming.consumers import DetectEpisodes
from sentry.anomaly_detection.streaming.detect import (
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
SAMPLES = REQUESTS._replace(metric=Metric.COUNT_SAMPLE)
ERRORS = SeriesKey(1, "prod", Signal.ERRORS, Metric.COUNT)
ERROR_RATE = SeriesKey(1, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
CONFIG = RateShiftTrackerConfig()
# The error rate goes from 2% to 5% at SHIFT and back at RECOVERY.
SHIFT, RECOVERY, END = 150, 210, 270


def _progress(minute: int) -> SeriesMessage:
    return SeriesMessage(
        progress=Progress(
            source=Source(topic="obs", partition=0),
            through_ms=START_MS + minute * MINUTE_MS,
            source_partitions=1,
        )
    )


def _messages(buckets_per_minute: int = 1, progress_every: int = 1) -> list[SeriesMessage]:
    messages = [_progress(0)]
    for minute in range(END):
        errors = 50.0 if SHIFT <= minute < RECOVERY else 20.0
        for index in range(buckets_per_minute):
            values = [
                (key, value / buckets_per_minute)
                for key, value in ((REQUESTS, 1000.0), (SAMPLES, 1000.0), (ERRORS, errors))
            ]
            bucket = ProjectBucket(
                project_id=1,
                start=START + minute * MINUTE + index * MINUTE / buckets_per_minute,
                width_ms=MINUTE_MS // buckets_per_minute,
                values=values,
            )
            messages.append(SeriesMessage(bucket=bucket))
        if (minute + 1) % progress_every == 0:
            messages.append(_progress(minute + 1))
    return messages


def _state() -> DetectorState:
    window_ms = rate_shift_window_minutes(CONFIG) * MINUTE_MS
    state = DetectorState(history=HistoryState(window_ms=window_ms, source_topics=["obs"]))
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


def test_a_rate_shift_opens_and_closes_an_episode() -> None:
    opened, closed = _feed(_state(), enumerate(_messages()))

    assert opened.action == "open"
    assert opened.episode.series_key == ERROR_RATE
    assert opened.episode.change_type == ChangeType.CHANGE_POINT
    assert opened.episode.start == START + SHIFT * MINUTE
    assert (opened.episode.expected, opened.episode.actual) == (0.02, 0.05)
    assert opened.minute == opened.episode.detected_at
    assert START + SHIFT * MINUTE < opened.minute < START + RECOVERY * MINUTE

    assert closed.action == "close"
    assert closed.episode.start == opened.episode.start
    assert closed.minute == closed.episode.ended_at
    assert closed.minute > START + RECOVERY * MINUTE


def test_matches_one_tracker_over_the_whole_series() -> None:
    buckets = [message.bucket for message in _messages() if message.bucket is not None]
    tracker = RateShiftTracker(
        build(SeriesRow(Minute(row.ts), row.key, row.value) for b in buckets for row in b.rows()),
        Baseline({}),
        CONFIG,
    )
    expected: list[EpisodeEvent] = []
    for index in range(END):
        minute = START + index * MINUTE
        expected.extend(
            EpisodeEvent.from_action(fake_organization_id(1), action, minute, episode)
            for action, episode in tracker.step(minute)
        )

    assert len(expected) == 2
    assert _feed(_state(), enumerate(_messages())) == expected


@pytest.mark.parametrize(("buckets_per_minute", "progress_every"), [(4, 1), (1, 90), (4, 90)])
def test_bucket_width_and_watermark_jumps_dont_change_the_episodes(
    buckets_per_minute: int, progress_every: int
) -> None:
    messages = _messages(buckets_per_minute, progress_every)

    assert _feed(_state(), enumerate(messages)) == _feed(_state(), enumerate(_messages()))


# Before any check passes, while checks count towards opening, while open, and in cooldown.
@pytest.mark.parametrize(
    ("stop", "active"), [(100, 0), (SHIFT + 22, 1), (SHIFT + 40, 1), (RECOVERY + 25, 1)]
)
def test_restoring_a_dump_and_replaying_matches_an_uninterrupted_run(
    stop: int, active: int
) -> None:
    messages = list(enumerate(_messages()))
    uninterrupted = _state()
    expected = _feed(uninterrupted, messages)

    before = _state()
    split = 1 + 2 * stop
    events = _feed(before, messages[:split])
    assert len(before.rate_shifts[0].active) == active
    restored = DetectorState.parse_raw(before.json())
    assert restored == before

    low_water = restored.history.partitions[0].low_water()
    assert events + _feed(restored, messages[low_water:]) == expected
    assert restored == uninterrupted


def test_fake_organizations_are_stable_and_shared_between_projects() -> None:
    organization_ids = [fake_organization_id(project_id) for project_id in range(1, 101)]

    assert organization_ids == [fake_organization_id(project_id) for project_id in range(1, 101)]
    assert len(set(organization_ids)) == 7


def test_a_minute_with_an_unknown_bucket_is_unknown() -> None:
    window = SeriesWindow(REQUESTS, START, 30_000, [None, 1.0, 2.0, 3.0])

    assert [row.value for row in minute_rows(window)] == [None, 5.0]


def test_strategy_produces_episodes_then_progress_and_commits_low_water() -> None:
    buckets, episodes = Topic("ad2-series-buckets"), Topic("ad2-episodes")
    storage: MemoryMessageStorage[KafkaPayload] = MemoryMessageStorage()
    broker = LocalBroker(storage, MockedClock())
    broker.create_topic(episodes, partitions=1)
    commit = mock.Mock()
    state = _state()
    strategy = DetectEpisodes(state, CONFIG, commit, buckets, 1, broker.get_producer(), episodes, 1)

    for offset, message in enumerate(_messages()):
        payload = KafkaPayload(None, message.json(exclude_none=True).encode(), [])
        strategy.submit(Message(BrokerValue(payload, Partition(buckets, 0), offset, START)))
    strategy.poll()

    produced: list[KafkaPayload] = []
    while (stored := storage.consume(Partition(episodes, 0), len(produced))) is not None:
        produced.append(stored.payload)
    decoded = [EpisodeMessage.parse_raw(payload.value) for payload in produced]
    events = [(p.key, m.event) for p, m in zip(produced, decoded) if m.event is not None]
    org_id = fake_organization_id(1)
    assert [(key, event.organization_id, event.action) for key, event in events] == [
        (str(org_id).encode(), org_id, "open"),
        (str(org_id).encode(), org_id, "close"),
    ]

    # Progress for a minute follows the episodes it decided.
    opened = next(index for index, message in enumerate(decoded) if message.event is not None)
    progress = decoded[opened + 1].progress
    assert progress is not None
    assert progress.source == Source(topic="ad2-series-buckets", partition=0)
    minute_end = events[0][1].minute + MINUTE
    assert progress.through_ms == int(minute_end.timestamp()) * 1000
    # The oldest bucket still in the window.
    commit.assert_called_once_with(
        {Partition(buckets, 0): 1 + 2 * (END - rate_shift_window_minutes(CONFIG))}, force=False
    )
