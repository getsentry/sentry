from collections import Counter
from collections.abc import Mapping
from datetime import timedelta

import pytest

from sentry.anomaly_detection.checkpoint import codec
from sentry.anomaly_detection.checkpoint.replay import snapshot
from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    EpisodeAction,
    Metric,
    Minute,
    Promotion,
    SeriesKey,
    Service,
    Signal,
    Urgency,
    episode_key,
    hour_of,
    utc_minute,
)
from sentry.anomaly_detection.correlation.call_graph import CallDirection, CallGraph
from sentry.anomaly_detection.correlation.correlator import (
    AnomalyAction,
    AnomalyActionKind,
    Correlator,
)
from sentry.anomaly_detection.correlation.footprint import (
    FOOTPRINT_DEFERRED,
    CallEdge,
    FootprintResult,
    SliceStats,
    TraceFootprint,
    service_of,
    service_slice_of,
)
from sentry.anomaly_detection.correlation.shared_dependencies import (
    DependencySlice,
    SharedDependencies,
    SharedDependencyConfig,
    SharedDependencyEvidence,
    learn_shared_dependencies,
)
from sentry.anomaly_detection.evaluation.distributions import poisson_sf
from sentry.anomaly_detection.evaluation.novelty import HourlyCoverage, Novelty
from sentry.anomaly_detection.evaluation.organization import OrgEvaluator

START = utc_minute(2024, 1, 1)
MINUTE = timedelta(minutes=1)
LATENCY = Metric.P95_DURATION
CHECKOUT = SeriesKey(1, "production", Signal.ENDPOINTS, LATENCY, "/checkout")
ORDERS = SeriesKey(2, "production", Signal.OUTBOUND_DB, LATENCY, "orders")
# The same-named database of another service.
REPLICA = ORDERS._replace(project_id=3)
EVERY_MINUTE = (1 << 60) - 1


def _episode(
    key: SeriesKey, start: Minute = START, change_type: ChangeType = ChangeType.SLOWDOWN
) -> Episode:
    return Episode(key, change_type, start, 100, 10, 0.9, open_ratio=10, peak_ratio=10)


def _observe_window(novelty: Novelty, key: SeriesKey, start: Minute, end: Minute) -> None:
    for offset in range((end - start) // MINUTE):
        novelty.observe(key, start + offset * MINUTE)


def _two_weeks_of_coverage(mask: int) -> HourlyCoverage:
    return {hour_of(START) + timedelta(hours=hour): mask for hour in range(14 * 24)}


class _Traces:
    def __init__(self, footprints: Mapping[SeriesKey, FootprintResult]) -> None:
        self.footprints = footprints
        self.calls: list[tuple[SeriesKey, Minute]] = []

    def footprint(
        self, episode: Episode, detected_at: Minute, observation_end: Minute
    ) -> FootprintResult:
        self.calls.append((episode.key, observation_end))
        return self.footprints.get(episode.key)


def _checkout_footprint(target: SeriesKey = ORDERS, share: float = 0.8) -> TraceFootprint:
    return TraceFootprint(
        slices={service_slice_of(target): SliceStats(share, 100)},
        edges=Counter(
            {CallEdge(service_of(CHECKOUT), "orders.example.com", service_of(target)): 2}
        ),
    )


ARRIVAL_ORDERS = [
    pytest.param(True, id="routine-first"),
    pytest.param(False, id="open-first"),
]


def _in_arrival_order(
    routine: Episode, unusual: Episode, *, routine_first: bool
) -> tuple[EpisodeAction, EpisodeAction]:
    routine_action: EpisodeAction = ("routine", routine)
    open_action: EpisodeAction = ("open", unusual)
    return (routine_action, open_action) if routine_first else (open_action, routine_action)


@pytest.mark.parametrize(
    ("primary", "alias"),
    [
        (
            SeriesKey(1, "production", Signal.ERRORS, Metric.COUNT),
            SeriesKey(1, "production", Signal.ERRORS, Metric.COUNT_UNIQUE_USER),
        ),
        (
            SeriesKey(1, "production", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST),
            SeriesKey(1, "production", Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST),
        ),
        (CHECKOUT, CHECKOUT._replace(metric=Metric.FAILURE_RATE)),
    ],
)
def test_signal_aliases_are_one_piece_of_evidence(primary: SeriesKey, alias: SeriesKey) -> None:
    first, second = _episode(primary), _episode(alias, START + MINUTE)
    correlator = Correlator()
    opened = correlator.step(START + 2 * MINUTE, [("open", first)])
    joined = correlator.step(START + 3 * MINUTE, [("open", second)])

    assert len(correlator.anomalies) == 1
    assert opened[0].anomaly is joined[0].anomaly
    assert joined[0].anomaly.episodes == [first, second]
    assert {action.independent_count for action in joined} == {1}


def test_same_slice_alias_requires_nearby_onsets() -> None:
    latency = _episode(CHECKOUT)
    failures = _episode(
        CHECKOUT._replace(metric=Metric.FAILURE_RATE), START + timedelta(hours=6), ChangeType.SPIKE
    )
    correlator = Correlator()
    (opened,) = correlator.step(latency.start, [("open", latency)])
    actions = correlator.step(failures.start, [("open", failures)])

    assert actions[0].kind == "open"
    assert actions[0].anomaly is not opened.anomaly
    assert len(correlator.anomalies) == 2


def test_timing_alone_does_not_anomaly_projects() -> None:
    correlator = Correlator()
    actions = correlator.step(START, [("open", _episode(CHECKOUT)), ("open", _episode(ORDERS))])

    assert [action.kind for action in actions] == ["open", "open"]
    assert len(correlator.anomalies) == 2


def test_trace_link_localizes_downstream_and_closes_after_all_changes_end() -> None:
    checkout, orders = _episode(CHECKOUT), _episode(ORDERS, START + MINUTE)
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    opened = correlator.step(START + 2 * MINUTE, [("open", checkout)])[0]
    joined = correlator.step(START + 3 * MINUTE, [("open", orders)])

    assert len(correlator.anomalies) == 1
    assert all(action.independent_count == 2 for action in joined)
    assert joined[0].anomaly is opened.anomaly
    assert joined[0].root is orders
    assert opened.anomaly.localization == "2/production database orders"
    assert opened.anomaly.blast_radius == [Service(1, "production"), Service(2, "production")]
    assert opened.anomaly.urgency == Urgency.MEDIUM

    checkout = checkout.replace(ended_at=START + 5 * MINUTE)
    orders = orders.replace(ended_at=START + 30 * MINUTE)
    assert not correlator.step(START + 5 * MINUTE, [("close", checkout)])
    assert not correlator.step(START + 25 * MINUTE, [])
    assert not correlator.step(START + 30 * MINUTE, [("expire", orders)])
    assert not correlator.step(START + 44 * MINUTE, [])
    closed = correlator.step(START + 45 * MINUTE, [])
    assert [(action.kind, action.anomaly.id) for action in closed] == [("close", opened.anomaly.id)]
    assert not correlator.step(START + 46 * MINUTE, [])


def test_generic_service_trace_touch_is_not_a_cross_project_link() -> None:
    totals = SeriesKey(2, "production", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint(totals)}))
    inputs: list[EpisodeAction] = [
        ("open", _episode(CHECKOUT)),
        ("open", _episode(totals, change_type=ChangeType.SPIKE)),
    ]
    actions = correlator.step(START, inputs)

    assert len([action for action in actions if action.kind == "open"]) == 2


@pytest.mark.parametrize("footprint", [FOOTPRINT_DEFERRED, None], ids=["deferred", "no-traces"])
def test_service_total_without_footprint_links_its_slice_by_timing(
    footprint: FootprintResult,
) -> None:
    total = SeriesKey(1, "production", Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST)
    part = _episode(CHECKOUT._replace(metric=Metric.FAILURE_RATE), change_type=ChangeType.SPIKE)
    total_event = _episode(total, START + MINUTE, ChangeType.SPIKE)
    correlator = Correlator(_Traces({total: footprint}))
    opened = correlator.step(part.start, [("open", part)])[0]
    actions = correlator.step(total_event.start, [("open", total_event)])

    assert actions[0].kind == "join"
    assert actions[0].anomaly is opened.anomaly
    # Timing alone doesn't make the total and its slice one piece of evidence.
    assert actions[0].independent_count == 2


@pytest.mark.parametrize("routine_first", ARRIVAL_ORDERS)
def test_routine_downstream_change_supports_localization_without_independent_evidence(
    routine_first: bool,
) -> None:
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    checkout, orders = _episode(CHECKOUT), _episode(ORDERS)
    first, second = _in_arrival_order(orders, checkout, routine_first=routine_first)
    correlator.step(START, [first])
    actions = correlator.step(START + MINUTE, [second])

    assert len(correlator.anomalies) == 1
    assert actions[0].root is orders
    assert actions[0].anomaly.episodes == [checkout, orders]
    assert all(action.independent_count == 1 for action in actions)

    promoted = correlator.step(START + 2 * MINUTE, [("open", orders)])
    assert promoted
    assert all(action.independent_count == 2 for action in promoted)


@pytest.mark.parametrize("routine_first", ARRIVAL_ORDERS)
def test_routine_downstream_change_supports_source_promoted_on_escalation(
    routine_first: bool,
) -> None:
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    escalated_at = START + 40 * MINUTE
    checkout, orders = _episode(CHECKOUT), _episode(ORDERS, escalated_at)
    promotions = {episode_key(checkout): Promotion(escalated_at, checkout.open_ratio, escalated_at)}
    first, second = _in_arrival_order(orders, checkout, routine_first=routine_first)
    correlator.step(escalated_at, [first], promotions)
    actions = correlator.step(escalated_at + MINUTE, [second], promotions)

    assert len(correlator.anomalies) == 1
    assert actions[0].root is orders
    assert actions[0].anomaly.episodes == [checkout, orders]


@pytest.mark.parametrize(
    ("orders_escalations", "expected_action", "anomaly_count"),
    [
        pytest.param([], "open", 2, id="only-checkout-started-recently"),
        pytest.param([(START + 45 * MINUTE, 20)], "join", 1, id="orders-also-worsened"),
    ],
)
def test_new_failure_mode_requires_nearby_change_in_its_own_service(
    orders_escalations: list[tuple[Minute, float]],
    expected_action: AnomalyActionKind,
    anomaly_count: int,
) -> None:
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    orders = _episode(ORDERS)
    checkout = _episode(CHECKOUT, START + 40 * MINUTE)
    failure = _episode(
        SeriesKey(ORDERS.project_id, ORDERS.env, Signal.NEW_ISSUE, Metric.COUNT, "ORDERS-1"),
        START + 46 * MINUTE,
        ChangeType.NEW_FAILURE_MODE,
    )
    correlator.step(orders.start, [("open", orders)])
    assert correlator.step(checkout.start, [("open", checkout)])[0].kind == "join"

    correlator.refresh(orders.replace(escalations=orders_escalations))
    actions = correlator.step(failure.start, [("open", failure)])

    assert actions[0].kind == expected_action
    assert len(correlator.anomalies) == anomaly_count


def _failure_rate_spike(actual: float, expected: float, ratio: float) -> Episode:
    return Episode(
        CHECKOUT._replace(metric=Metric.FAILURE_RATE),
        ChangeType.SPIKE,
        START,
        actual,
        expected,
        0.9,
        open_ratio=ratio,
        peak_ratio=ratio,
    )


def test_failure_urgency_uses_the_observed_failure_rate() -> None:
    # The detector ratio includes a prior, so a jump from 0.1% to 100% failures opens at a
    # ratio far below the observed change.
    outage = _failure_rate_spike(actual=1.0, expected=0.001, ratio=9)
    actions = Correlator().step(START, [("open", outage)])

    assert actions[0].anomaly.urgency == Urgency.MEDIUM


def test_failure_urgency_follows_a_rising_failure_rate_that_cannot_escalate() -> None:
    episode = _failure_rate_spike(actual=0.15, expected=0.01, ratio=8)
    correlator = Correlator()
    (opened,) = correlator.step(START, [("open", episode)])
    assert opened.anomaly.urgency == Urgency.LOW

    # A new peak arrives as an update, not an escalation: a share capped at 100% can't triple.
    actions = correlator.step(
        START + MINUTE, [("update", episode.replace(peak_ratio=20, actual=0.45))]
    )

    (raised,) = actions
    assert raised.kind == "urgency"
    assert raised.anomaly is opened.anomaly
    assert raised.anomaly.urgency == Urgency.MEDIUM


def test_routine_escalation_sets_urgency_when_opening_without_an_anomaly() -> None:
    rate = SeriesKey(1, "production", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
    episode = _episode(rate, change_type=ChangeType.SPIKE)
    correlator = Correlator()
    assert not correlator.step(START, [("routine", episode)])
    promotion = Promotion(START + MINUTE, episode.open_ratio, START + MINUTE)

    actions = correlator.step(
        START + MINUTE, [("open", episode)], {episode_key(episode): promotion}
    )

    assert actions[0].kind == "open"
    assert actions[0].anomaly.urgency == Urgency.HIGH


def test_common_cause_merges_anomalies_and_remaps_members() -> None:
    cart = SeriesKey(3, "production", Signal.ENDPOINTS, LATENCY, "/cart")
    checkout, cart_event, orders = _episode(CHECKOUT), _episode(cart), _episode(ORDERS)
    cart_footprint = TraceFootprint(
        slices={service_slice_of(ORDERS): SliceStats(1, 100)},
        edges=Counter({CallEdge(service_of(cart), "orders.example.com", service_of(ORDERS)): 1}),
    )
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint(), cart: cart_footprint}))
    correlator.step(START + MINUTE, [("open", checkout), ("open", cart_event)])
    merged = correlator.step(START + 2 * MINUTE, [("open", orders)])

    assert len(correlator.anomalies) == 1
    survivor = correlator.by_episode[episode_key(orders)]
    assert correlator.by_episode[episode_key(checkout)] is survivor
    assert correlator.by_episode[episode_key(cart_event)] is survivor
    assert survivor.root is orders
    (closed,) = [action for action in merged if action.kind == "close"]
    assert closed.merged_into == survivor.id
    assert closed.independent_count == 1
    assert correlator.independent_count(survivor) == 3


def test_merge_carries_sustained_urgency_after_recovery() -> None:
    dependency_key = ORDERS._replace(project_id=CHECKOUT.project_id)
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint(dependency_key)}))
    checkout = _episode(CHECKOUT)
    (opened,) = correlator.step(START, [("open", checkout)])
    checkout = checkout.replace(sustained_at=START + 30 * MINUTE)
    correlator.step(START + 30 * MINUTE, [("update", checkout)])
    assert opened.anomaly.urgency == Urgency.MEDIUM
    checkout = checkout.replace(ended_at=START + 31 * MINUTE)
    correlator.step(START + 31 * MINUTE, [("close", checkout)])

    dependency = _episode(dependency_key, START + 34 * MINUTE)
    (dependency_opened,) = correlator.step(dependency.start, [("open", dependency)])
    assert dependency_opened.anomaly.urgency == Urgency.LOW
    restarted = _episode(CHECKOUT, START + 36 * MINUTE)
    actions = correlator.step(restarted.start, [("open", restarted)])

    (closed,) = [action for action in actions if action.kind == "close"]
    assert closed.anomaly is opened.anomaly
    assert closed.merged_into == dependency_opened.anomaly.id
    (survivor,) = correlator.anomalies
    assert survivor is dependency_opened.anomaly
    assert survivor.urgency == Urgency.MEDIUM


@pytest.mark.parametrize(
    ("second_issue_id", "expected_action", "anomaly_count"),
    [(123, "join", 1), (456, "open", 2)],
)
def test_same_issue_matches_structured_issue_ids(
    second_issue_id: int, expected_action: AnomalyActionKind, anomaly_count: int
) -> None:
    first = _episode(CHECKOUT).replace(issue_ids=(123,))
    second = _episode(CHECKOUT._replace(env="staging"), START + MINUTE).replace(
        issue_ids=(second_issue_id,)
    )
    correlator = Correlator()
    (opened,) = correlator.step(first.start, [("open", first)])

    actions = correlator.step(second.start, [("open", second)])

    assert [(action.kind, action.episode) for action in actions] == [(expected_action, second)]
    assert len(correlator.anomalies) == anomaly_count
    assert opened.anomaly.driving_issues == [123]


def test_deferred_footprint_is_retried_after_checkpoint_restore() -> None:
    checkout = _episode(CHECKOUT)
    unrelated = _episode(
        SeriesKey(3, "production", Signal.ENDPOINTS, LATENCY, "/help"), START + MINUTE
    )
    traces = _Traces({CHECKOUT: FOOTPRINT_DEFERRED})
    projects = (CHECKOUT.project_id, ORDERS.project_id, unrelated.key.project_id)
    evaluator = OrgEvaluator(traces, projects=projects)
    (opened,) = evaluator.correlator.step(checkout.start, [("open", checkout)])
    evaluator.correlator.step(unrelated.start, [("open", unrelated)])
    assert (CHECKOUT, unrelated.start + MINUTE) in traces.calls

    orders = _episode(ORDERS, START + 2 * MINUTE)
    next_traces = _Traces({CHECKOUT: _checkout_footprint()})
    checkpoint = codec.decode(codec.encode(snapshot(evaluator, orders.start)))
    restored = OrgEvaluator(next_traces, projects=projects, checkpoint=checkpoint)
    actions = restored.correlator.step(orders.start, [("open", orders)])

    assert (CHECKOUT, orders.start + MINUTE) in next_traces.calls
    assert all(key != unrelated.key for key, _ in next_traces.calls)
    assert actions[0].kind == "join"
    assert actions[0].anomaly.id == opened.anomaly.id
    assert actions[0].root is orders


def test_shared_dependency_learning_links_repeated_coinciding_onsets_without_traces() -> None:
    varied_onsets = [START + timedelta(hours=i * 9, minutes=i * 7) for i in range(6)]
    history = {
        ORDERS: [_episode(ORDERS, onset) for onset in varied_onsets],
        REPLICA: [_episode(REPLICA, onset + MINUTE) for onset in varied_onsets],
    }
    now = START + timedelta(days=3)
    observed_hours = {hour_of(START) + timedelta(hours=i): EVERY_MINUTE for i in range(72)}
    coverage = {key: observed_hours for key in history}
    correlator = Correlator()
    correlator.shared = learn_shared_dependencies(history, now, coverage=coverage)
    actions = correlator.step(
        now, [("open", _episode(ORDERS, now)), ("open", _episode(REPLICA, now))]
    )

    assert len(correlator.anomalies) == 1
    assert all(action.independent_count == 1 for action in actions)
    assert "shared with" in actions[-1].anomaly.localization


def test_shared_dependency_learning_ignores_onsets_explained_by_hourly_activity() -> None:
    # Coinciding onsets that each slice's minute-of-hour activity explains, such as an
    # hourly job, are not a shared dependency, however often they coincide.
    now = START + timedelta(days=3)
    hourly = {
        key: [_episode(key, START + timedelta(hours=hour)) for hour in range(72)]
        for key in (ORDERS, REPLICA)
    }
    observed_hours = {hour_of(START) + timedelta(hours=i): EVERY_MINUTE for i in range(72)}

    shared = learn_shared_dependencies(hourly, now, coverage=dict.fromkeys(hourly, observed_hours))

    assert shared.evidence_for(ORDERS, REPLICA) is None


def test_shared_learning_counts_staggered_incidents_in_novelty_history_once() -> None:
    now = START + timedelta(days=3)
    novelty = Novelty()
    for key in (ORDERS, REPLICA):
        _observe_window(novelty, key, START, now)
        _observe_window(novelty, key._replace(metric=Metric.FAILURE_RATE), START, now)

    def record_incident(onset: Minute) -> None:
        # Failures follow the slowdown within the coincidence tolerance, while it's open.
        for key in (ORDERS, REPLICA):
            slowdown = _episode(key, onset)
            failures = _episode(
                key._replace(metric=Metric.FAILURE_RATE), onset + 2 * MINUTE, ChangeType.SPIKE
            )
            novelty.record(slowdown)
            novelty.record(failures)
            # Episodes are recorded when they open and end later.
            novelty.refresh(slowdown.replace(ended_at=onset + 10 * MINUTE))
            novelty.refresh(failures.replace(ended_at=onset + 10 * MINUTE))

    def learned_evidence() -> SharedDependencyEvidence | None:
        return learn_shared_dependencies(
            novelty.state.history, now, coverage=novelty.state.coverage
        ).evidence_for(ORDERS, REPLICA)

    incidents = [START + timedelta(hours=9 * i, minutes=7 * i) for i in range(1, 4)]
    for onset in incidents[:2]:
        record_incident(onset)
    assert learned_evidence() is None

    record_incident(incidents[2])
    evidence = learned_evidence()
    assert evidence is not None
    assert evidence.coinciding_onsets == 3


def test_shared_learning_uses_joint_coverage_not_unobserved_history() -> None:
    novelty = Novelty()
    end = START + timedelta(hours=5)
    _observe_window(novelty, ORDERS, START, end)
    _observe_window(novelty, REPLICA, START - timedelta(days=13), end)
    for offset in range(3):
        onset = START + timedelta(hours=offset)
        novelty.record(_episode(ORDERS, onset))
        novelty.record(_episode(REPLICA, onset))

    shared = learn_shared_dependencies(novelty.state.history, end, coverage=novelty.state.coverage)

    assert shared.evidence_for(ORDERS, REPLICA) is None


def test_shared_learning_does_not_depend_on_project_order() -> None:
    end = START + timedelta(days=14)
    dense = [
        START + timedelta(hours=hour, minutes=minute) for hour in range(336) for minute in (10, 16)
    ]
    sparse = [START + timedelta(hours=hour, minutes=13) for hour in range(10)]
    same_onsets = [START + timedelta(hours=hour, minutes=40) for hour in range(22)]

    for dense_key, sparse_key in ((ORDERS, REPLICA), (REPLICA, ORDERS)):
        novelty = Novelty()
        _observe_window(novelty, dense_key, START, end)
        _observe_window(novelty, sparse_key, START, end)
        for key, starts in ((dense_key, dense), (sparse_key, sparse)):
            for onset in [*starts, *same_onsets]:
                novelty.record(_episode(key, onset))

        shared = learn_shared_dependencies(
            novelty.state.history, end, coverage=novelty.state.coverage
        )
        assert shared.evidence_for(ORDERS, REPLICA) is None


def test_shared_learning_counts_staggered_cross_metric_incidents_once() -> None:
    rate = ORDERS._replace(metric=Metric.FAILED_PER_REQUEST)
    replica_rate = REPLICA._replace(metric=Metric.FAILED_PER_REQUEST)
    count = ORDERS._replace(metric=Metric.COUNT)
    replica_count = REPLICA._replace(metric=Metric.COUNT)
    end = START + timedelta(days=14)
    starts = [START + timedelta(hours=hour, minutes=minute) for hour, minute in ((1, 10), (4, 30))]
    observed = _two_weeks_of_coverage(EVERY_MINUTE)
    # Each slice's failure rate starts one minute after its latency, and its count one more.
    lags = {
        ORDERS: timedelta(),
        REPLICA: timedelta(),
        rate: MINUTE,
        replica_rate: MINUTE,
        count: 2 * MINUTE,
        replica_count: 2 * MINUTE,
    }
    history: dict[SeriesKey, list[Episode]] = {}
    for key, lag in lags.items():
        history[key] = []
        for start in starts:
            history[key].append(_episode(key, start + lag).replace(ended_at=start + 3 * MINUTE))
    coverage = dict.fromkeys(history, observed)

    shared = learn_shared_dependencies(history, end, coverage=coverage)
    assert shared.evidence_for(ORDERS, REPLICA) is None

    # A nearby start after the preceding episode ends is a distinct incident.
    for key in (rate, replica_rate):
        history[key].append(_episode(key, starts[-1] + 3 * MINUTE))

    evidence = learn_shared_dependencies(history, end, coverage=coverage).evidence_for(
        ORDERS, REPLICA
    )
    assert evidence is not None
    assert evidence.coinciding_onsets == 3


def test_shared_learning_counts_chances_in_joint_coverage_across_hour_boundary() -> None:
    end = START + timedelta(days=14)
    mostly_observed = ((1 << 59) - 1) & ~1  # Minutes 1-58, not the minutes of the incidents.
    sparse = _two_weeks_of_coverage(mostly_observed)
    dense = _two_weeks_of_coverage(EVERY_MINUTE)
    history: dict[SeriesKey, list[Episode]] = {ORDERS: [], REPLICA: []}
    for hour in range(3):
        left = START + timedelta(hours=hour, minutes=59)
        right = left + MINUTE
        sparse[hour_of(left)] |= 1 << 59
        sparse[hour_of(right)] |= 1
        history[ORDERS].append(_episode(ORDERS, left))
        history[REPLICA].append(_episode(REPLICA, right))

    both_dense = learn_shared_dependencies(history, end, coverage={ORDERS: dense, REPLICA: dense})
    assert both_dense.evidence_for(ORDERS, REPLICA) is not None
    one_sparse = learn_shared_dependencies(history, end, coverage={ORDERS: dense, REPLICA: sparse})
    assert one_sparse.evidence_for(ORDERS, REPLICA) is None


def test_shared_learning_ignores_coverage_before_capped_history() -> None:
    # Two services call the same API from hourly jobs, so their onsets coincide by schedule.
    job = SeriesKey(1, "prod", Signal.OUTBOUND_HTTP, LATENCY, "api.example.com")
    other_job = job._replace(project_id=2)
    until = START + timedelta(days=14)
    novelty = Novelty()
    for key in (job, other_job):
        _observe_window(novelty, key, START, until)
        for hour in range(14 * 24):
            novelty.record(_episode(key, START + timedelta(hours=hour, minutes=5)))

    novelty.cap_history(64)
    shared = learn_shared_dependencies(
        novelty.state.history,
        until,
        coverage=novelty.state.coverage,
        complete_since=novelty.state.complete_since,
    )

    # Coverage from before the cap, without its onsets, would make these look beyond chance.
    assert shared.evidence_for(job, other_job) is None


def test_shared_learning_needs_more_evidence_when_more_pairs_are_compared() -> None:
    until = START + timedelta(days=14)
    observed = _two_weeks_of_coverage(EVERY_MINUTE)
    incidents = [START + timedelta(hours=9 * i, minutes=7 * i) for i in range(1, 4)]
    history = {key: [_episode(key, onset) for onset in incidents] for key in (ORDERS, REPLICA)}

    def learned_evidence(
        config: SharedDependencyConfig | None = None,
    ) -> SharedDependencyEvidence | None:
        return learn_shared_dependencies(
            history, until, coverage=dict.fromkeys(history, observed), config=config
        ).evidence_for(ORDERS, REPLICA)

    evidence = learned_evidence()
    assert evidence is not None
    # Passes with margin while it is the only pair compared.
    chance = poisson_sf(evidence.coinciding_onsets, evidence.expected_by_chance)
    config = SharedDependencyConfig(max_chance_probability=2 * chance)
    assert learned_evidence(config) is not None

    # Two namesakes with unrelated episodes make six pairs, each held to a sixth of this.
    for project_id in (4, 5):
        namesake = ORDERS._replace(project_id=project_id)
        history[namesake] = [
            _episode(namesake, START + timedelta(days=project_id, hours=hour)) for hour in range(3)
        ]
    assert learned_evidence(config) is None


class _SharedRoutine:
    """ORDERS and a replica each share a dependency with a support slice; a third
    project's database has the same name. ORDERS and the namesake are already open."""

    def __init__(self) -> None:
        support_key = ORDERS._replace(project_id=4)
        support_slice = DependencySlice(
            service_of(support_key), support_key.signal, support_key.dim_value
        )
        self.learned = SharedDependencies(
            {
                frozenset(
                    (support_slice, DependencySlice(service_of(key), key.signal, key.dim_value))
                ): SharedDependencyEvidence(coinciding_onsets=3, expected_by_chance=0.01)
                for key in (ORDERS, REPLICA)
            }
        )
        self.correlator = Correlator()
        self.first, self.second = _episode(ORDERS), _episode(REPLICA)
        self.support = _episode(support_key)
        namesake = _episode(ORDERS._replace(project_id=5))
        self.correlator.step(START, [("open", namesake), ("open", self.first)])

    def assert_bridged(self, actions: list[AnomalyAction]) -> None:
        correlator, support = self.correlator, self.support
        owner = correlator.by_episode[episode_key(support)]
        assert len(correlator.state.open_anomalies) == 2
        assert set(owner.members) == {
            episode_key(episode) for episode in (self.first, self.second, support)
        }
        assert owner.members[episode_key(support)].routine
        assert correlator.independent_count(owner) == 1
        assert episode_key(support) not in correlator.state.routine
        assert any(action.kind == "close" and action.merged_into == owner.id for action in actions)


def test_shared_routine_before_learning_bridges_anomalies_without_joining_namesake() -> None:
    scenario = _SharedRoutine()
    scenario.correlator.step(START, [("routine", scenario.support)])
    scenario.correlator.shared = scenario.learned
    actions = scenario.correlator.step(START + MINUTE, [("open", scenario.second)])

    scenario.assert_bridged(actions)


def test_shared_routine_after_opens_bridges_anomalies_without_joining_namesake() -> None:
    scenario = _SharedRoutine()
    scenario.correlator.shared = scenario.learned
    scenario.correlator.step(START + MINUTE, [("open", scenario.second)])
    assert len(scenario.correlator.state.open_anomalies) == 3
    actions = scenario.correlator.step(START + 2 * MINUTE, [("routine", scenario.support)])

    scenario.assert_bridged(actions)


def test_late_downstream_change_cannot_explain_earlier_onset() -> None:
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    correlator.step(START, [("open", _episode(CHECKOUT))])
    late = START + 40 * MINUTE
    actions = correlator.step(late, [("open", _episode(ORDERS, late))])

    assert len(correlator.anomalies) == 2
    assert actions[0].kind == "open"


def test_pruning_keeps_a_closed_anomaly_needed_by_a_routine_restart() -> None:
    correlator = Correlator()
    original = _episode(ORDERS)
    (opened,) = correlator.step(START, [("open", original)])
    original = original.replace(ended_at=START + 10 * MINUTE)
    correlator.step(START + 10 * MINUTE, [("close", original)])
    restarted = _episode(ORDERS, START + 15 * MINUTE)
    correlator.step(restarted.start, [("routine", restarted)])
    (closed,) = correlator.step(START + 25 * MINUTE, [])
    assert closed.kind == "close"

    later = START + 80 * MINUTE
    correlator.prune(later)
    actions = correlator.step(later, [("open", restarted)])

    assert len(correlator.anomalies) == 1
    assert actions[0].kind == "reopen"
    assert actions[0].anomaly.id == opened.anomaly.id
    assert actions[0].independent_count == 1


def test_pruning_members_keeps_restart_evidence_of_a_closed_anomaly() -> None:
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    checkout, orders = _episode(CHECKOUT), _episode(ORDERS, START + MINUTE)
    (opened,) = correlator.step(checkout.start, [("open", checkout)])
    correlator.step(orders.start, [("open", orders)])
    assert opened.anomaly.root is orders
    checkout = checkout.replace(ended_at=START + 5 * MINUTE)
    correlator.step(START + 5 * MINUTE, [("close", checkout)])
    orders = orders.replace(ended_at=START + 6 * MINUTE)
    correlator.step(START + 6 * MINUTE, [("close", orders)])
    restarted = _episode(CHECKOUT, START + 10 * MINUTE)
    correlator.step(restarted.start, [("routine", restarted)])
    assert [action.kind for action in correlator.step(START + 21 * MINUTE, [])] == ["close"]

    later = START + 80 * MINUTE
    correlator.prune_members(later)
    correlator.prune(later)
    actions = correlator.step(later, [("open", restarted)])

    assert actions[0].kind == "reopen"
    assert actions[0].anomaly.id == opened.anomaly.id


def test_series_ending_and_restarting_in_one_minute_continues_its_anomaly() -> None:
    correlator = Correlator()
    original = _episode(ORDERS)
    (opened,) = correlator.step(original.start, [("open", original)])
    restarted = _episode(ORDERS, START + timedelta(hours=3))
    original = original.replace(ended_at=restarted.start)
    actions = correlator.step(restarted.start, [("close", original), ("open", restarted)])

    assert len(correlator.anomalies) == 1
    assert actions[0].kind == "join"
    assert actions[0].anomaly is opened.anomaly
    assert actions[0].independent_count == 1


@pytest.mark.parametrize("routine_first", ARRIVAL_ORDERS)
def test_same_series_routine_change_supports_an_open_change(routine_first: bool) -> None:
    unusual = _episode(CHECKOUT)
    routine = _episode(CHECKOUT, START + MINUTE, ChangeType.SPIKE)
    first, second = _in_arrival_order(routine, unusual, routine_first=routine_first)
    correlator = Correlator()
    correlator.step(START, [first])
    correlator.step(START + MINUTE, [second])

    (anomaly,) = correlator.anomalies
    assert anomaly.episodes == [unusual, routine]
    assert anomaly.members[episode_key(routine)].routine
    assert correlator.independent_count(anomaly) == 1
    assert episode_key(routine) not in correlator.state.routine


@pytest.mark.parametrize(
    "effect_first", [pytest.param(True, id="effect-first"), pytest.param(False, id="peer-first")]
)
def test_routine_change_merges_every_anomaly_it_supports(effect_first: bool) -> None:
    # ORDERS is downstream of CHECKOUT and shares a dependency with REPLICA.
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    correlator.shared = SharedDependencies(
        {
            frozenset(
                DependencySlice(service_of(key), key.signal, key.dim_value)
                for key in (ORDERS, REPLICA)
            ): SharedDependencyEvidence(coinciding_onsets=3, expected_by_chance=0.01)
        }
    )
    checkout, replica, orders = _episode(CHECKOUT), _episode(REPLICA), _episode(ORDERS)
    for episode in (checkout, replica) if effect_first else (replica, checkout):
        correlator.step(START, [("open", episode)])
    assert len(correlator.state.open_anomalies) == 2

    correlator.step(START + MINUTE, [("routine", orders)])

    (anomaly,) = correlator.state.open_anomalies.values()
    assert set(anomaly.members) == {episode_key(e) for e in (checkout, replica, orders)}
    assert anomaly.members[episode_key(orders)].routine


@pytest.mark.parametrize(
    ("metric", "noun"),
    [(Metric.COUNT, "errors"), (Metric.COUNT_UNIQUE_USER, "affected users")],
)
def test_service_wide_errors_localize_by_what_was_counted(metric: Metric, noun: str) -> None:
    errors = _episode(
        SeriesKey(1, "production", Signal.ERRORS, metric), change_type=ChangeType.SPIKE
    )
    actions = Correlator().step(START, [("open", errors)])

    assert actions[0].anomaly.localization == f"1/production {noun} (service-wide)"


def _service(project_id: int) -> Service:
    return Service(project_id, "production")


def _total(project_id: int) -> SeriesKey:
    return SeriesKey(project_id, "production", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)


def _call_edges(*calls: tuple[int, int, int]) -> Counter[CallEdge]:
    edges: Counter[CallEdge] = Counter()
    for caller, callee, count in calls:
        edges[CallEdge(_service(caller), f"{callee}.example.com", _service(callee))] = count
    return edges


@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        pytest.param([(1, 2, 3), (2, 1, 1)], CallDirection.DOWNSTREAM, id="more-calls-forward"),
        pytest.param([(1, 2, 1), (2, 1, 3)], CallDirection.UPSTREAM, id="more-calls-back"),
        pytest.param([(1, 2, 2), (2, 1, 2)], CallDirection.DOWNSTREAM, id="tie"),
        pytest.param([(2, 1, 2), (1, 2, 2)], CallDirection.DOWNSTREAM, id="tie-listed-in-reverse"),
    ],
)
def test_majority_call_graph_keeps_one_direction_per_service_pair(
    calls: list[tuple[int, int, int]], expected: CallDirection
) -> None:
    edges = _call_edges(*calls)

    majority_graph = CallGraph(edges, majority_direction_only=True)
    assert majority_graph.direction(_total(1), _total(2)) == expected
    # Without a majority, calls in both directions leave the pair unordered.
    assert CallGraph(edges).direction(_total(1), _total(2)) is None


def test_majority_call_graph_bounds_depth_in_call_cycles() -> None:
    graph = CallGraph(_call_edges((1, 2, 1), (2, 3, 1), (3, 1, 1)), majority_direction_only=True)

    assert set(graph.service_depth) == {_service(1), _service(2), _service(3)}
    assert max(graph.service_depth.values()) <= 3
    assert graph.direction(_total(1), _total(2)) is None
    assert graph.direction(_total(3), _total(1)) is None


def test_majority_call_graph_sorts_series_along_the_longest_call_path() -> None:
    # Calls relax in caller order, so 4 -> 3 is seen after 3 -> 2; 4 -> 2 is a shortcut.
    graph = CallGraph(_call_edges((3, 2, 1), (4, 2, 1), (4, 3, 1)), majority_direction_only=True)
    database = SeriesKey(4, "production", Signal.OUTBOUND_DB, LATENCY, "orders")
    endpoint = SeriesKey(4, "production", Signal.ENDPOINTS, LATENCY, "/checkout")
    keys = [_total(2), _total(3), database, endpoint, _total(4)]

    assert graph.service_depth == {_service(3): 1, _service(2): 2}
    assert sorted(keys, key=graph.call_path_sort_key) == [
        _total(4),
        endpoint,
        database,
        _total(3),
        _total(2),
    ]


def test_promoting_routine_support_carries_the_promotion_to_its_member() -> None:
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    checkout, orders = _episode(CHECKOUT), _episode(ORDERS)
    correlator.step(START, [("routine", orders)])
    correlator.step(START + MINUTE, [("open", checkout)])
    member = correlator.by_episode[episode_key(orders)].members[episode_key(orders)]
    assert (member.routine, member.onset, member.detected_at) == (True, START, START)

    promotion = Promotion(START + 6 * MINUTE, 30.0, START + 5 * MINUTE)
    correlator.step(START + 6 * MINUTE, [("open", orders)], {episode_key(orders): promotion})

    assert (member.routine, member.ratio, member.escalated) == (False, 30.0, True)
    assert (member.onset, member.detected_at) == (START + 5 * MINUTE, START + 6 * MINUTE)


def test_refresh_replaces_member_root_and_routine_snapshots() -> None:
    correlator = Correlator(_Traces({CHECKOUT: _checkout_footprint()}))
    checkout, orders = _episode(CHECKOUT), _episode(ORDERS, START + 40 * MINUTE)
    (opened,) = correlator.step(START, [("open", checkout)])
    correlator.step(orders.start, [("routine", orders)])

    grown, routine = checkout.replace(peak_ratio=30), orders.replace(peak_ratio=4)
    correlator.refresh(grown)
    correlator.refresh(routine)

    assert opened.anomaly.root is grown
    assert opened.anomaly.members[episode_key(checkout)].episode is grown
    assert correlator.state.routine[episode_key(orders)] is routine
