from collections.abc import Sequence
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from snuba_sdk import Column, Condition, Op, Query

from sentry.anomaly_detection.checkpoint.replay import advance_org
from sentry.anomaly_detection.contracts import (
    Episode,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    Urgency,
    utc_minute,
)
from sentry.anomaly_detection.evaluation import organization as pipeline
from sentry.anomaly_detection.inputs import new_failures
from sentry.anomaly_detection.inputs.measurements import ERROR_USER
from sentry.anomaly_detection.inputs.shapes import DAY, DailyShapes, day_of
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.search.events.types import SnubaRow
from tests.sentry.anomaly_detection.test_helpers import NoFootprints

# Each test runs with episodes shared with detectors and with copies; see conftest.
pytestmark = pytest.mark.usefixtures("detector_snapshots")

START = utc_minute(2024, 1, 8, 12)
MINUTES = 200
PROJECT = 42
ENV = "production"
CHECKOUT = "/checkout"
REPORTS = "/reports"


def _at(minute: int) -> Minute:
    return START + timedelta(minutes=minute)


def _evaluate(rows: Sequence[SeriesRow[Minute]]) -> Sequence[pipeline.AnomalyDecision]:
    return pipeline.evaluate_org(
        rows=rows,
        shapes={},
        start=START,
        end=_at(MINUTES),
        footprints=NoFootprints(),
        projects=(PROJECT,),
    )


def _endpoint_rows(
    *, endpoint: str = CHECKOUT, slow_minutes: range = range(0), slow_samples: float = 100.0
) -> list[SeriesRow[Minute]]:
    return [
        SeriesRow(_at(i), SeriesKey(PROJECT, ENV, Signal.ENDPOINTS, metric, endpoint), value)
        for i in range(MINUTES)
        for metric, value in (
            (Metric.COUNT, 200.0),
            (Metric.COUNT_SAMPLE, slow_samples if i in slow_minutes else 100.0),
            (Metric.P95_DURATION, 400.0 if i in slow_minutes else 100.0),
        )
    ]


def _traffic_rows(drop_minutes: set[int]) -> list[SeriesRow[Minute]]:
    return [
        SeriesRow(_at(i), SeriesKey(PROJECT, ENV, Signal.REQUESTS, metric), value)
        for i in range(MINUTES)
        for metric, value in (
            (Metric.COUNT, 250.0 if i in drop_minutes else 1000.0),
            (Metric.COUNT_SAMPLE, 125.0 if i in drop_minutes else 500.0),
        )
    ]


def _failure_rows(endpoint: str) -> list[SeriesRow[Minute]]:
    return [
        SeriesRow(
            _at(i),
            SeriesKey(PROJECT, ENV, Signal.ENDPOINTS, Metric.FAILURE_RATE, endpoint),
            0.09 if 124 <= i < 138 else 0.03,
        )
        for i in range(MINUTES)
    ]


def _assert_transitions(
    decisions: Sequence[pipeline.AnomalyDecision], *, opened: int, closed: int, urgency: Urgency
) -> None:
    assert [(d.timestamp, d.is_resolved, d.urgency) for d in decisions] == [
        (_at(opened), False, urgency),
        (_at(closed), True, urgency),
    ]
    activation, resolution = decisions
    assert (activation.project_id, activation.env) == (PROJECT, ENV)
    assert (resolution.project_id, resolution.env) == (PROJECT, ENV)
    assert activation.group_key == resolution.group_key
    # The slower endpoint is the root in these fixtures. The resolution retains
    # evidence of the episode, not the normal measurements at resolution time.
    assert (
        activation.evidence
        == resolution.evidence
        == {
            "signal": "endpoints",
            "change_type": "slowdown",
            "started_at": _at(120).isoformat(),
            "actual": 400.0,
            "expected": 100.0,
            "confidence": 0.99,
            "metric": "p95",
            "dimension_value": "/checkout",
            "series": {
                "dataset": "spans",
                "aggregate": "p95(span.duration)",
                "query": "is_transaction:true",
                "group_by": "transaction",
            },
        }
    )


def test_traffic_drop_needs_eight_flagged_minutes_in_the_last_ten() -> None:
    # A short slowdown alone is low urgency and hidden. The traffic drop is what makes
    # the group visible, so the issue activation pins when the 8-of-10 rule opens.
    slowdown = _endpoint_rows(slow_minutes=range(120, 136))
    seven = {120, 121, 122, 124, 125, 127, 128}
    assert not _evaluate(slowdown + _traffic_rows(seven | {130}))

    decisions = _evaluate(slowdown + _traffic_rows(seven | {129}))
    # Drop recovers at 139 (10 normal minutes). Slowdown recovers at 155 (20 normal
    # minutes at the evidence cap). Correlation closes 15 quiet minutes after the last recovery.
    _assert_transitions(decisions, opened=129, closed=170, urgency=Urgency.LOW)


def test_single_sample_per_minute_does_not_create_a_slowdown() -> None:
    # Keep the reported p95 and extrapolated volume fixed while changing the sample count.
    slow_minutes = range(120, 156)
    thin = _endpoint_rows(slow_minutes=slow_minutes, slow_samples=1.0)
    assert not _evaluate(thin)
    # The drop would corroborate any incorrectly opened p95 change, even one that
    # never reaches the sustained-slowdown promotion threshold on its own.
    assert not _evaluate(thin + _traffic_rows(set(range(120, 128))))

    decisions = _evaluate(_endpoint_rows(slow_minutes=slow_minutes))
    # A lone 4x slowdown is first visible after 30 minutes, not at its 3-of-5 detection.
    _assert_transitions(decisions, opened=150, closed=190, urgency=Urgency.MEDIUM)


def test_two_metrics_on_one_endpoint_are_not_independent_evidence() -> None:
    endpoints = _endpoint_rows(slow_minutes=range(120, 132)) + _endpoint_rows(endpoint=REPORTS)
    # A six-point rise is detectable but too small for a medium-urgency failure spike.
    # The slowdown is also too short for sustained promotion.
    assert not _evaluate(endpoints + _failure_rows(CHECKOUT))

    # Different endpoints with nearby onsets join by timing, but count independently.
    decisions = _evaluate(endpoints + _failure_rows(REPORTS))
    # Slowdown recovers at 150 and the failure rate at 157; quiet starts at the latter.
    _assert_transitions(decisions, opened=126, closed=172, urgency=Urgency.LOW)


def test_registered_projects_keep_independent_slowdown_lifecycles() -> None:
    rows = _endpoint_rows(slow_minutes=range(120, 156))
    other_project = 43
    other_rows = [
        row._replace(key=row.key._replace(project_id=other_project, env="staging")) for row in rows
    ]
    decisions = pipeline.evaluate_org(
        rows=rows + other_rows,
        shapes={},
        start=START,
        end=_at(MINUTES),
        footprints=NoFootprints(),
        projects=(other_project, PROJECT),
    )
    assert [(d.timestamp, d.is_resolved, d.urgency) for d in decisions] == [
        (_at(150), False, Urgency.MEDIUM),
        (_at(150), False, Urgency.MEDIUM),
        (_at(190), True, Urgency.MEDIUM),
        (_at(190), True, Urgency.MEDIUM),
    ]
    project_decisions = [d for d in decisions if d.project_id == PROJECT]
    assert project_decisions == list(_evaluate(rows))
    other_open, other_close = [d for d in decisions if d.project_id == other_project]
    assert other_open.group_key == other_close.group_key
    assert other_open.group_key != project_decisions[0].group_key
    assert other_open.env == other_close.env == "staging"


class FirstUserErrors:
    """Answer new-failure error queries for one group; each user's first event is
    received at its own timestamp."""

    def __init__(self, group: Group, first_users: Sequence[datetime]) -> None:
        self.group = group
        self.first_users = first_users
        self.run_start = START
        self.offsets: list[int] = []

    def __call__(self, _organization: Organization, query: Query, _referrer: str) -> list[SnubaRow]:
        bounds = {
            (condition.lhs.name, condition.op): condition.rhs
            for condition in query.where or ()
            if isinstance(condition, Condition)
            and isinstance(condition.lhs, Column)
            and isinstance(condition.rhs, datetime)
        }
        times = [
            ts
            for ts in self.first_users
            if bounds["timestamp", Op.GTE] <= ts < bounds["received", Op.LT]
            and ts < bounds["timestamp", Op.LT]
        ]
        if query.groupby == [Column(ERROR_USER)]:
            return self._user_page(query, times)
        if not times:
            return []
        users = len(times)
        prior_users = sum(ts < self.run_start for ts in times)
        return [
            {
                "group_id": self.group.id,
                "users": users,
                "count()": users,
                "env": ENV,
                "prior_users": prior_users,
                "interval_users": users - prior_users,
            }
        ]

    def _user_page(self, query: Query, times: list[datetime]) -> list[SnubaRow]:
        assert query.limit is not None
        offset = query.offset.offset if query.offset else 0
        self.offsets.append(offset)
        return [{"first_seen": ts} for ts in times[offset : offset + query.limit.limit]]


@pytest.mark.parametrize(
    ("prior_day", "closing_day", "new_users", "expected", "page_offsets"),
    [
        pytest.param(
            300.0,
            600.0,
            [(56, 14), (57, 1), (59, 15), (60, 1)],
            [(57, 10, 15.0, 0.5), (58, 15, 15.0, 0.9)],
            [0],
            id="preserve-earlier-crossing-on-rise",
        ),
        pytest.param(
            300.0,
            600.0,
            [(56, 10), (59, 5), (60, 15)],
            [(57, 10, 15.0, 0.5), (61, 30, 30.0, 0.9)],
            [0],
            id="use-new-threshold-in-boundary-observation",
        ),
        pytest.param(
            24_000.0,
            12_310.0,
            [(56, 620)],
            [(57, 10, 1200.0, 0.5), (60, 620, 615.5, 0.9)],
            [0, 500],
            id="promote-existing-audience-on-fall",
        ),
    ],
)
def test_new_failure_thresholds_match_live_and_catchup_across_midnight(
    prior_day: float,
    closing_day: float,
    new_users: list[tuple[int, int]],
    expected: list[tuple[int, int, float, float]],
    page_offsets: list[int],
) -> None:
    # Minute 60 is midnight, where the daily shapes' users medians change.
    eve = START.replace(hour=23)
    midnight = day_of(eve) + timedelta(days=1)

    def at(minute: int) -> Minute:
        return eve + timedelta(minutes=minute)

    organization = Organization(id=1)
    project = Project(id=PROJECT, organization=organization)
    group = Group(id=1, project=project, first_seen=at(56), message="failure")
    # These timestamps represent the first occurrence of each distinct user.
    first_users = [at(minute) for minute, count in new_users for _ in range(count)]
    minute_rows = [
        SeriesRow(at(minute), SeriesKey(PROJECT, ENV, Signal.ERRORS, Metric.COUNT), float(count))
        for minute, count in new_users
    ]
    service = Service(PROJECT, ENV)
    medians = {
        # The day before the eve is never observed, so its median must not matter.
        midnight - timedelta(days=2): 60_000.0,
        midnight - timedelta(days=1): prior_day,
        midnight: closing_day,
    }

    error_rows = FirstUserErrors(group, first_users)

    def run(boundaries: Sequence[int]) -> tuple[list[Episode], list[pipeline.AnomalyDecision]]:
        issues: list[Episode] = []
        decisions: list[pipeline.AnomalyDecision] = []
        checkpoint = None
        for left, right in zip(boundaries[:-1], boundaries[1:], strict=True):
            start, end = at(left), at(right)
            error_rows.run_start = start
            # Match the scheduler: each run reads the shapes of its end's day, which
            # cover that day and the day before.
            day = day_of(end)
            shapes = DailyShapes(
                day,
                frozenset({PROJECT}),
                {},
                {covered: {service: medians[covered]} for covered in (day - DAY, day)},
            )
            rows = [row for row in minute_rows if start <= row.ts < end]
            new_issues = new_failures.collect_new_failure_modes(
                organization,
                [project],
                new_failures.new_failure_thresholds(shapes),
                start,
                end,
            )
            issues.extend(new_issues)
            batch, checkpoint = advance_org(
                rows=rows,
                shapes=shapes.series,
                start=start,
                end=end,
                new_issues=new_issues,
                checkpoint=checkpoint,
                footprints=NoFootprints(),
                projects=(PROJECT,),
            )
            decisions.extend(batch)
        return issues, decisions

    new_group = new_failures.NewGroup(group.id, group.message, at(56), False)
    with (
        patch.object(new_failures, "_new_groups", lambda *_: [new_group]),
        patch.object(new_failures, "_ISSUE_USER_PAGE_SIZE", 500),
        patch.object(new_failures, "run_errors", error_rows),
    ):
        live = run(range(55, 64))
        assert run((55, 60, 63)) == live
        error_rows.offsets.clear()
        assert run((55, 63)) == live
    assert error_rows.offsets == page_offsets
    issues, decisions = live
    assert [
        (episode.detected_at, episode.actual, episode.expected, episode.confidence)
        for episode in issues
    ] == [
        (at(minute), users, threshold, confidence)
        for minute, users, threshold, confidence in expected
    ]
    (opened,) = decisions
    assert not opened.is_resolved
    assert opened.timestamp == at(expected[-1][0])
