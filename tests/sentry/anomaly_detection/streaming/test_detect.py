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
    SeriesSlice,
    Signal,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.organization import OrgEvaluator
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTrackerConfig
from sentry.anomaly_detection.streaming.aggregate import (
    ProjectPartial,
    SeriesMessage,
    Totals,
    slice_rows,
)
from sentry.anomaly_detection.streaming.consumers import DetectEpisodes
from sentry.anomaly_detection.streaming.detect import (
    Detectors,
    DetectorState,
    LiveSeries,
    fake_organization_id,
    rate_shift_window_minutes,
)
from sentry.anomaly_detection.streaming.episodes import EpisodeEvent, EpisodeMessage
from sentry.anomaly_detection.streaming.history import HistoryState
from sentry.anomaly_detection.streaming.observation import Progress, Source

START = utc_minute(2024, 1, 8, 12)
START_MS = int(START.timestamp()) * 1000
MINUTE = timedelta(minutes=1)
MINUTE_MS = 60_000
REQUESTS = SeriesKey(1, "prod", Signal.REQUESTS, Metric.COUNT)
ERRORS = SeriesSlice(1, "prod", Signal.ERRORS)
FAILED = SeriesSlice(1, "prod", Signal.FAILED_REQUESTS)
ERROR_RATE = SeriesKey(1, "prod", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
CHECKOUT = SeriesSlice(1, "prod", Signal.ENDPOINTS, "/checkout")
CHECKOUT_FAILURES = CHECKOUT.series(Metric.FAILURE_RATE)
CONFIG = RateShiftTrackerConfig()
WINDOW = rate_shift_window_minutes(CONFIG)

type Traffic = dict[SeriesSlice, Totals]


def _traffic(
    requests: float = 1000.0, errors: float = 20.0, checkout_failures: float = 1 / 64
) -> Traffic:
    traffic = {
        REQUESTS.slice: Totals(requests, int(requests)),
        CHECKOUT: Totals(128.0, 128, 128.0 * checkout_failures),
    }
    return traffic | ({ERRORS: Totals(errors, int(errors))} if errors else {})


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


def _progress(minute: int, shard: int = 0, shards: int = 1) -> SeriesMessage:
    return SeriesMessage(
        progress=Progress(
            source=Source(topic="obs", partition=shard),
            through_ms=START_MS + minute * MINUTE_MS,
            source_partitions=shards,
        )
    )


def _messages(
    timeline: list[Traffic],
    buckets_per_minute: int = 1,
    progress_every: int = 1,
    shards: int = 1,
) -> list[SeriesMessage]:
    """Each minute's traffic split evenly over its buckets and the aggregator's partitions."""
    messages = [_progress(0, shard, shards) for shard in range(shards)]
    parts = buckets_per_minute * shards
    for minute, traffic in enumerate(timeline):
        for index in range(parts if traffic else 0):
            partial = ProjectPartial(
                source=Source(topic="obs", partition=index % shards),
                project_id=1,
                start=_minute(minute) + index // shards * MINUTE / buckets_per_minute,
                width_ms=MINUTE_MS // buckets_per_minute,
                # The samples add back up, whatever it divides into.
                slices=[
                    (
                        key,
                        Totals(
                            t.weight / parts, (t.samples + index) // parts, t.failed_weight / parts
                        ),
                    )
                    for key, t in traffic.items()
                ],
            )
            messages.append(SeriesMessage(partial=partial))
        if (minute + 1) % progress_every == 0:
            messages += [_progress(minute + 1, shard, shards) for shard in range(shards)]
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
        if message.partial is not None:
            state.history.partitions[0].apply_partial(offset, message.partial)
        elif message.progress is not None:
            if state.history.partitions[0].apply_progress(offset, message.progress):
                events.extend(state.advance(0, CONFIG))
    return events


def _run(timeline: list[Traffic]) -> list[EpisodeEvent]:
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
    idle: Traffic = dict.fromkeys((REQUESTS.slice, ERRORS, FAILED, CHECKOUT), Totals())
    evaluator = OrgEvaluator(mock.Mock(), projects=[1])
    expected: list[EpisodeEvent] = []
    for index, traffic in enumerate(TIMELINE):
        minute = _minute(index)
        rows = [
            SeriesRow(minute, row.key, row.value)
            for key, totals in (idle | traffic).items()
            for row in slice_rows(minute, key, totals)
        ]
        expected.extend(
            EpisodeEvent.from_action(fake_organization_id(1), action, minute, episode)
            for action, episode in evaluator._evaluate_measurements(minute, rows)
        )

    assert len(expected) == 8
    assert _run(TIMELINE) == expected


@pytest.mark.parametrize(
    ("buckets_per_minute", "progress_every", "shards"),
    [(4, 1, 1), (1, 90, 1), (1, 1, 2), (4, 90, 2)],
)
def test_how_buckets_arrive_doesnt_change_the_episodes(
    buckets_per_minute: int, progress_every: int, shards: int
) -> None:
    messages = _messages(TIMELINE, buckets_per_minute, progress_every, shards)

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
    gone = {key: totals for key, totals in _traffic().items() if key != CHECKOUT}
    failing = _traffic(checkout_failures=0.5)

    events = _run([_traffic()] * 90 + [failing] * 5 + [gone] * (WINDOW + 5))

    assert _summary(events) == [
        ("open", CHECKOUT_FAILURES, ChangeType.SPIKE, 90),
        ("expire", CHECKOUT_FAILURES, ChangeType.SPIKE, 90),
    ]
    assert events[1].minute == _minute(94 + WINDOW)


def test_live_series_match_a_rebuild_every_minute() -> None:
    # Slices come and go: an endpoint leaves for longer than the history and returns, and
    # a service first reports errors alone, then requests, then goes silent.
    no_endpoint = {key: totals for key, totals in _traffic().items() if key != CHECKOUT}
    errors_only = {ERRORS: Totals(20.0, 20)}
    timeline = [errors_only] * 20 + [_traffic()] * 20 + [no_endpoint] * (WINDOW + 10)
    timeline += [_traffic()] * 20 + [{}] * (WINDOW + 10)
    state = _state()
    minutes = 0

    for offset, message in enumerate(_messages(timeline, buckets_per_minute=2)):
        _feed(state, [(offset, message)])
        live = state.detectors[0].live
        if message.progress is None or live.end_ms is None:
            continue
        rebuilt = LiveSeries()
        rebuilt.advance(state.history.partitions[0], live.slices)
        assert live == rebuilt
        minutes += 1

    # The first progress completes the minute before the timeline.
    assert minutes == len(timeline) + 1


def test_fake_organizations_are_stable_and_shared_between_projects() -> None:
    organization_ids = [fake_organization_id(project_id) for project_id in range(1, 101)]

    assert organization_ids == [fake_organization_id(project_id) for project_id in range(1, 101)]
    assert len(set(organization_ids)) == 7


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
        offset for offset, m in enumerate(messages) if m.partial and m.partial.start == oldest
    )
    commit.assert_called_once_with({Partition(buckets, 0): low_water}, force=False)
