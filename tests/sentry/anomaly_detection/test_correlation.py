from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    SeriesKey,
    Service,
    Signal,
)
from sentry.anomaly_detection.correlation.call_graph import CallDirection, CallGraph
from sentry.anomaly_detection.correlation.footprint import (
    CallEdge,
)
from sentry.anomaly_detection.correlation.shared_dependencies import (
    SharedDependencyConfig,
    SharedDependencyEvidence,
    learn_shared_dependencies,
)
from sentry.anomaly_detection.evaluation.distributions import poisson_sf
from sentry.anomaly_detection.evaluation.novelty import Novelty

START = datetime(2024, 1, 1, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
LATENCY = Metric.P95_DURATION
ORDERS = SeriesKey(2, "production", Signal.OUTBOUND_DB, LATENCY, "orders")


def _episode(
    key: SeriesKey, start: datetime = START, change_type: ChangeType = ChangeType.SLOWDOWN
) -> Episode:
    return Episode(key, change_type, start, 100, 10, 0.9, open_ratio=10, peak_ratio=10)


def _observe_window(novelty: Novelty, key: SeriesKey, start: datetime, end: datetime) -> None:
    for offset in range((end - start) // MINUTE):
        novelty.observe(key, start + offset * MINUTE)


def test_shared_learning_counts_staggered_incidents_in_novelty_history_once() -> None:
    replica = ORDERS._replace(project_id=3)
    now = START + timedelta(days=3)
    novelty = Novelty()
    for key in (ORDERS, replica):
        _observe_window(novelty, key, START, now)
        _observe_window(novelty, key._replace(metric=Metric.FAILURE_RATE), START, now)

    def record_incident(onset: datetime) -> None:
        # Failures follow the slowdown within the coincidence tolerance, while it's open.
        for key in (ORDERS, replica):
            slowdown = _episode(key, onset)
            failures = _episode(
                key._replace(metric=Metric.FAILURE_RATE), onset + 2 * MINUTE, ChangeType.SPIKE
            )
            novelty.record(slowdown)
            novelty.record(failures)
            # Episodes are recorded when they open and end later.
            slowdown.ended_at = failures.ended_at = onset + 10 * MINUTE

    def learned_evidence() -> SharedDependencyEvidence | None:
        return learn_shared_dependencies(
            novelty.state.history, now, coverage=novelty.state.coverage
        ).evidence_for(ORDERS, replica)

    incidents = [START + timedelta(hours=9 * i, minutes=7 * i) for i in range(1, 4)]
    for onset in incidents[:2]:
        record_incident(onset)
    assert learned_evidence() is None

    record_incident(incidents[2])
    evidence = learned_evidence()
    assert evidence is not None
    assert evidence.coinciding_onsets == 3


def test_shared_learning_uses_joint_coverage_not_unobserved_history() -> None:
    replica = ORDERS._replace(project_id=3)
    novelty = Novelty()
    end = START + timedelta(hours=5)
    _observe_window(novelty, ORDERS, START, end)
    _observe_window(novelty, replica, START - timedelta(days=13), end)
    for offset in range(3):
        onset = START + timedelta(hours=offset)
        novelty.record(_episode(ORDERS, onset))
        novelty.record(_episode(replica, onset))

    shared = learn_shared_dependencies(novelty.state.history, end, coverage=novelty.state.coverage)

    assert shared.evidence_for(ORDERS, replica) is None


def test_shared_learning_does_not_depend_on_project_order() -> None:
    replica = ORDERS._replace(project_id=3)
    end = START + timedelta(days=14)
    dense = [
        START + timedelta(hours=hour, minutes=minute) for hour in range(336) for minute in (10, 16)
    ]
    sparse = [START + timedelta(hours=hour, minutes=13) for hour in range(10)]
    same_onsets = [START + timedelta(hours=hour, minutes=40) for hour in range(22)]

    for dense_key, sparse_key in ((ORDERS, replica), (replica, ORDERS)):
        novelty = Novelty()
        _observe_window(novelty, dense_key, START, end)
        _observe_window(novelty, sparse_key, START, end)
        for key, starts in ((dense_key, dense), (sparse_key, sparse)):
            for onset in [*starts, *same_onsets]:
                novelty.record(_episode(key, onset))

        shared = learn_shared_dependencies(
            novelty.state.history, end, coverage=novelty.state.coverage
        )
        assert shared.evidence_for(ORDERS, replica) is None


def test_shared_learning_counts_staggered_cross_metric_incidents_once() -> None:
    replica = ORDERS._replace(project_id=3)
    rate = ORDERS._replace(metric=Metric.FAILED_PER_REQUEST)
    replica_rate = replica._replace(metric=Metric.FAILED_PER_REQUEST)
    end = START + timedelta(days=14)
    starts = [START + timedelta(hours=hour, minutes=minute) for hour, minute in ((1, 10), (4, 30))]
    observed = {START + timedelta(hours=hour): (1 << 60) - 1 for hour in range(336)}
    # The failure-rate metric of each slice starts one minute after its latency metric.
    lags = {ORDERS: timedelta(), replica: timedelta(), rate: MINUTE, replica_rate: MINUTE}
    history: dict[SeriesKey, list[Episode]] = {}
    for key, lag in lags.items():
        history[key] = []
        for start in starts:
            episode = _episode(key, start + lag)
            episode.ended_at = start + 3 * MINUTE
            history[key].append(episode)
    coverage = dict.fromkeys(history, observed)

    shared = learn_shared_dependencies(history, end, coverage=coverage)
    assert shared.evidence_for(ORDERS, replica) is None

    # A nearby start after the preceding episode ends is a distinct incident.
    for key in (rate, replica_rate):
        history[key].append(_episode(key, starts[-1] + 3 * MINUTE))

    evidence = learn_shared_dependencies(history, end, coverage=coverage).evidence_for(
        ORDERS, replica
    )
    assert evidence is not None
    assert evidence.coinciding_onsets == 3


def test_shared_learning_counts_chances_in_joint_coverage_across_hour_boundary() -> None:
    replica = ORDERS._replace(project_id=3)
    end = START + timedelta(days=14)
    mostly_observed = ((1 << 59) - 1) & ~1  # Minutes 1-58, not the minutes of the incidents.
    sparse = {START + timedelta(hours=hour): mostly_observed for hour in range(336)}
    dense = {hour: (1 << 60) - 1 for hour in sparse}
    history: dict[SeriesKey, list[Episode]] = {ORDERS: [], replica: []}
    for hour in range(3):
        left = START + timedelta(hours=hour, minutes=59)
        right = left + MINUTE
        sparse[left.replace(minute=0)] |= 1 << 59
        sparse[right] |= 1
        history[ORDERS].append(_episode(ORDERS, left))
        history[replica].append(_episode(replica, right))

    both_dense = learn_shared_dependencies(history, end, coverage={ORDERS: dense, replica: dense})
    assert both_dense.evidence_for(ORDERS, replica) is not None
    one_sparse = learn_shared_dependencies(history, end, coverage={ORDERS: dense, replica: sparse})
    assert one_sparse.evidence_for(ORDERS, replica) is None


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

    # Counting the dropped onsets' hours as quiet opportunities would make 64 scheduled
    # coinciding onsets look far beyond chance.
    assert shared.evidence_for(job, other_job) is None


def test_shared_learning_needs_more_evidence_when_more_pairs_are_compared() -> None:
    replica = ORDERS._replace(project_id=3)
    until = START + timedelta(days=14)
    observed = {START + timedelta(hours=hour): (1 << 60) - 1 for hour in range(336)}
    incidents = [START + timedelta(hours=9 * i, minutes=7 * i) for i in range(1, 4)]
    history = {key: [_episode(key, onset) for onset in incidents] for key in (ORDERS, replica)}

    def learned_evidence(
        config: SharedDependencyConfig | None = None,
    ) -> SharedDependencyEvidence | None:
        return learn_shared_dependencies(
            history, until, coverage=dict.fromkeys(history, observed), config=config
        ).evidence_for(ORDERS, replica)

    evidence = learned_evidence()
    assert evidence is not None
    # A threshold the pair passes with room to spare while it is the only pair compared.
    chance = poisson_sf(evidence.coinciding_onsets, evidence.expected_by_chance)
    config = SharedDependencyConfig(max_chance_probability=2 * chance)
    assert learned_evidence(config) is not None

    # Two more services have a database of the same name, with episodes at unrelated
    # times. Six pairs are compared instead of one, and each is held to a sixth of the
    # threshold.
    for project_id in (4, 5):
        namesake = ORDERS._replace(project_id=project_id)
        history[namesake] = [
            _episode(namesake, START + timedelta(days=project_id, hours=hour)) for hour in range(3)
        ]
    assert learned_evidence(config) is None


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
