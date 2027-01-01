from collections.abc import Mapping
from datetime import datetime, timedelta
from unittest import mock
from uuid import uuid4

from snuba_sdk import Column, Entity, Limit, Query

from sentry.anomaly_detection.contracts import (
    Episode,
    Metric,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    as_minute,
)
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.inputs import new_failures
from sentry.anomaly_detection.inputs.measurements import ERROR_USER, MAX_SLICES, collect
from sentry.anomaly_detection.inputs.new_failures import NewFailureThresholds
from sentry.anomaly_detection.inputs.query import error_where, run_errors
from sentry.anomaly_detection.inputs.shapes import day_of
from sentry.models.group import Group, GroupStatus
from sentry.snuba.referrer import Referrer
from sentry.testutils.cases import SnubaTestCase, SpanTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.types.group import GroupSubStatus


class TestAnomalyDetectionCollection(TestCase, SnubaTestCase, SpanTestCase):
    def test_collect_errors_excludes_stored_empty_user_from_distinct_count(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        timestamp = start + timedelta(seconds=15)
        group = self.create_group(project=self.project)
        # Insert directly so event normalization cannot discard the empty tag.
        users_by_event = {uuid4().hex: user for user in ("", "id:1", "id:1", "id:2")}
        for event_id, user in users_by_event.items():
            self.snuba_insert(
                (
                    2,
                    "insert",
                    {
                        "event_id": event_id,
                        "primary_hash": "a" * 32,
                        "group_id": group.id,
                        "project_id": self.project.id,
                        "message": "error",
                        "platform": "python",
                        "datetime": timestamp.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                        "data": {
                            "received": timestamp.timestamp(),
                            "tags": [["sentry:user", user], ["sentry:release", "v1"]],
                        },
                    },
                    {},
                )
            )

        end = start + timedelta(minutes=1)
        bucket = start
        stored = run_errors(
            self.organization,
            Query(
                match=Entity("events"),
                select=[Column("event_id"), Column(ERROR_USER)],
                where=error_where(self.project, bucket, end),
                limit=Limit(len(users_by_event) + 1),
            ),
            Referrer.ANOMALY_DETECTION_COLLECT.value,
        )
        # The empty-tag event is present, but Snuba does not count it as a third user.
        # Verify presence by event ID without depending on whether SQL returns null or ''.
        assert {row["event_id"]: row[ERROR_USER] or "" for row in stored} == users_by_event

        rows = collect(self.organization, [self.project], start, end, "1m")
        project = self.project.id
        errors, by_release = Signal.ERRORS, Signal.ERRORS_BY_RELEASE
        count, users = Metric.COUNT, Metric.COUNT_UNIQUE_USER
        assert sorted(rows) == [
            SeriesRow(bucket, SeriesKey(project, "", errors, count), 4.0),
            SeriesRow(bucket, SeriesKey(project, "", errors, users), 2.0),
            SeriesRow(bucket, SeriesKey(project, "", by_release, count, "v1"), 4.0),
            SeriesRow(bucket, SeriesKey(project, "", by_release, users, "v1"), 2.0),
        ]

    def test_collect_errors_counts_distinct_users_within_window(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=3)
        timestamp = start + timedelta(minutes=1, seconds=15)
        for when in (timestamp, timestamp + timedelta(seconds=1), end):
            self.store_event(
                data={
                    "message": "Checkout failed",
                    "environment": "production",
                    "timestamp": when.isoformat(),
                    "tags": {"sentry:user": self.user.email},
                },
                project_id=self.project.id,
            )

        rows = collect(self.organization, [self.project], start, end, "1m")

        bucket = timestamp.replace(second=0)
        project = self.project.id
        errors, count, users = Signal.ERRORS, Metric.COUNT, Metric.COUNT_UNIQUE_USER
        before, after = bucket - timedelta(minutes=1), bucket + timedelta(minutes=1)
        assert sorted(rows) == [
            SeriesRow(before, SeriesKey(project, "production", errors, count), 0.0),
            SeriesRow(before, SeriesKey(project, "production", errors, users), 0.0),
            SeriesRow(bucket, SeriesKey(project, "production", errors, count), 2.0),
            SeriesRow(bucket, SeriesKey(project, "production", errors, users), 1.0),
            SeriesRow(after, SeriesKey(project, "production", errors, count), 0.0),
            SeriesRow(after, SeriesKey(project, "production", errors, users), 0.0),
        ]

        # An errors-only scope remains covered after its last error leaves the window.
        quiet_start = end + timedelta(minutes=1)
        quiet_end = quiet_start + timedelta(minutes=1)
        quiet_bucket = quiet_start
        assert collect(self.organization, [self.project], quiet_start, quiet_end, "1m") == [
            SeriesRow(quiet_bucket, SeriesKey(project, "production", errors, count), 0.0),
            SeriesRow(quiet_bucket, SeriesKey(project, "production", errors, users), 0.0),
        ]

    def test_collect_request_failures_and_endpoint_latency_within_window(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=3)
        timestamp = start + timedelta(minutes=1, seconds=15)
        endpoint = "GET /checkout"
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"environment": "production", "transaction": endpoint},
                        "measurements": {"http.response.status_code": {"value": status}},
                    },
                    start_ts=when,
                    duration=duration,
                )
                for when, status, duration in (
                    (timestamp, 503, 250),
                    (timestamp, 200, 250),
                    (end, 503, 900),
                )
            ]
        )

        rows = collect(self.organization, [self.project], start, end, "1m")

        bucket = timestamp.replace(second=0)
        project = self.project.id
        assert all(start <= row[0] < end for row in rows)
        totals = {
            (row.ts, row.key.signal, row.key.metric): row.value
            for row in rows
            if row.key.signal in {"requests", "failed_requests"}
        }
        assert totals == {
            (start, "requests", Metric.COUNT): 0.0,
            (start, "requests", Metric.COUNT_SAMPLE): 0.0,
            (bucket, "failed_requests", Metric.COUNT): 1.0,
            (bucket, "failed_requests", Metric.COUNT_SAMPLE): 1.0,
            (bucket, "requests", Metric.COUNT): 2.0,
            (bucket, "requests", Metric.COUNT_SAMPLE): 2.0,
            (bucket + timedelta(minutes=1), "requests", Metric.COUNT): 0.0,
            (bucket + timedelta(minutes=1), "requests", Metric.COUNT_SAMPLE): 0.0,
        }
        p95 = Metric.P95_DURATION
        assert [row for row in rows if row.ts == bucket and row.key.metric == p95] == [
            SeriesRow(
                bucket, SeriesKey(project, "production", Signal.ENDPOINTS, p95, endpoint), 250.0
            ),
        ]

    def test_collect_distinguishes_omitted_and_literal_none_span_environments(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        timestamp = start + timedelta(seconds=15)
        endpoint = "GET /checkout"
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"transaction": endpoint, **tags},
                        "measurements": {"http.response.status_code": {"value": status}},
                    },
                    start_ts=timestamp,
                    duration=duration,
                )
                for tags, status, duration in (
                    ({}, 503, 250),
                    ({"environment": "None"}, 200, 500),
                    ({"environment": "None"}, 200, 500),
                )
            ]
        )

        rows = collect(self.organization, [self.project], start, start + timedelta(minutes=2), "1m")
        bucket = start
        idle = bucket + timedelta(minutes=1)
        for metric in (Metric.COUNT, Metric.COUNT_SAMPLE):
            assert {
                (ts, signal, env): value
                for ts, (_, env, signal, name, _), value in rows
                if name == metric and signal in {"requests", "failed_requests"}
            } == {
                (bucket, "requests", ""): 1.0,
                (bucket, "requests", "None"): 2.0,
                (bucket, "failed_requests", ""): 1.0,
                (bucket, "failed_requests", "None"): 0.0,
                (idle, "requests", ""): 0.0,
                (idle, "requests", "None"): 0.0,
            }
        assert {
            (env, dim): value
            for ts, (_, env, signal, metric, dim), value in rows
            if ts == bucket and signal == "endpoints" and metric == Metric.P95_DURATION
        } == {("", endpoint): 250.0, ("None", endpoint): 500.0}

    def test_collect_clean_requests_and_outbound_only_environment(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=1)
        timestamp = start + timedelta(seconds=15)
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {
                            "environment": "production",
                            "transaction": "GET /checkout",
                        },
                        "measurements": {"http.response.status_code": {"value": 200}},
                    },
                    start_ts=timestamp,
                ),
                self.create_span(
                    {
                        "sentry_tags": {
                            "environment": "worker",
                            "op": "http.client",
                            "domain": "Other",
                        }
                    },
                    start_ts=timestamp,
                    duration=250,
                ),
            ]
        )

        series = build(collect(self.organization, [self.project], start, end, "1m"))

        bucket = start
        project = self.project.id
        assert series[SeriesKey(project, "production", Signal.REQUESTS, Metric.COUNT)] == {
            bucket: 1.0
        }
        assert series[SeriesKey(project, "production", Signal.ERRORS, Metric.COUNT)] == {
            bucket: 0.0
        }
        assert series[
            SeriesKey(project, "production", Signal.ERRORS, Metric.COUNT_UNIQUE_USER)
        ] == {bucket: 0.0}
        assert series[
            SeriesKey(project, "production", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
        ] == {bucket: 0.0}
        assert {key.signal for key in series if key.env == "worker"} == {Signal.OUTBOUND_HTTP}
        assert series[
            SeriesKey(project, "worker", Signal.OUTBOUND_HTTP, Metric.P95_DURATION, "Other")
        ] == {bucket: 250.0}

    @with_feature("projects:anomaly-detector-ai-signals")
    def test_collect_ai_spans(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=1)
        timestamp = start + timedelta(seconds=15)
        self.store_spans(
            [
                self.create_span(
                    {
                        "sentry_tags": {"environment": "production", "status": status},
                        "data": {"gen_ai.operation.type": operation, **attributes},
                    },
                    start_ts=timestamp,
                )
                for operation, attributes, status in (
                    (
                        "ai_client",
                        {
                            "gen_ai.request.model": "model-a",
                            "gen_ai.response.model": "model-a-2026-01-01",
                        },
                        "ok",
                    ),
                    (
                        "ai_client",
                        {"gen_ai.request.model": "model-a", "gen_ai.response.model": "model-a"},
                        "internal_error",
                    ),
                    (
                        "ai_client",
                        {"gen_ai.request.model": "model-b", "gen_ai.cost.total_tokens": 0.5},
                        "ok",
                    ),
                    ("tool", {"gen_ai.tool.name": "search"}, "ok"),
                    ("tool", {"gen_ai.tool.name": "search"}, "internal_error"),
                )
            ]
        )

        with self.feature({"projects:anomaly-detector-ai-signals": False}):
            assert collect(self.organization, [self.project], start, end, "1m") == []

        series = build(collect(self.organization, [self.project], start, end, "1m"))

        assert {
            (key.signal, key.dim_value): values[as_minute(start)]
            for key, values in series.items()
            if key.metric == Metric.FAILURE_RATE
        } == {
            (Signal.AI_MODELS, "model-a"): 0.5,
            (Signal.AI_MODELS, "model-b"): 0.0,
            (Signal.AI_TOOLS, "search"): 0.5,
        }
        cost = SeriesKey(self.project.id, "production", Signal.AI_CALLS, Metric.COST)
        assert series[cost] == {start: 0.5}
        quiet = build(
            collect(self.organization, [self.project], end, end + timedelta(minutes=1), "1m")
        )
        assert quiet[cost] == {end: 0.0}

    def test_unnamed_database_spans_do_not_consume_slice_slots(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=1)
        timestamp = start + timedelta(seconds=15)
        names = {f"database-{index}" for index in range(MAX_SLICES)}
        self.store_spans(
            [
                self.create_span(
                    {
                        "sentry_tags": {"environment": "worker", "category": "db"},
                        "data": attributes,
                    },
                    start_ts=timestamp,
                )
                for attributes in [
                    *({"db.name": name} for name in names),
                    {},
                    {},
                    {"db.name": ""},
                    {"db.name": ""},
                ]
            ]
        )

        rows = collect(self.organization, [self.project], start, end, "1m")

        assert {row.key.dim_value for row in rows if row.key.signal == "outbound_db"} == names


class TestAnomalyDetectionIssueEnrichment(TestCase, SnubaTestCase):
    def _group(self, first_seen: datetime, message: str = "Checkout failed") -> Group:
        return self.create_group(project=self.project, first_seen=first_seen, message=message)

    def _error(
        self,
        group: Group,
        user: str | None,
        timestamp: datetime,
        received: datetime | None = None,
        title: str | None = None,
    ) -> None:
        # Insert directly: ingestion would stamp the wall clock as receive time.
        tags = [["environment", "prod"]]
        if user is not None:
            tags.append(["sentry:user", user])
        received = received or timestamp + timedelta(seconds=5)
        self.snuba_insert(
            (
                2,
                "insert",
                {
                    "event_id": uuid4().hex,
                    "primary_hash": uuid4().hex,
                    "group_id": group.id,
                    "project_id": self.project.id,
                    "message": group.message,
                    "platform": "python",
                    "datetime": timestamp.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                    "data": {
                        "received": received.timestamp(),
                        "tags": tags,
                        "title": group.message if title is None else title,
                    },
                },
                {},
            )
        )

    def _collect(
        self,
        thresholds: NewFailureThresholds | Mapping[Service, float],
        start: datetime,
        end: datetime,
    ) -> list[Episode]:
        return new_failures.collect_new_failure_modes(
            self.organization, [self.project], thresholds, start, end
        )

    def test_crosses_once_across_adjacent_runs_and_ignores_anonymous_events(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        late = start + timedelta(minutes=2)
        end = late + timedelta(minutes=1)
        group = self._group(start)
        for user, when in (
            *(("repeat", start) for _ in range(12)),
            *((f"user-{i}", start) for i in range(1, 9)),
            (None, start),
            ("user-9", late),
            ("user-10", end),
        ):
            self._error(group, user, when)
        thresholds = {Service(self.project.id, "prod"): 11.0}

        # Force a small SnQL page to exercise aggregate ordering and pagination.
        with mock.patch.object(new_failures, "_ISSUE_USER_PAGE_SIZE", 4):
            (weak,) = self._collect(thresholds, start, end)
            # The next run replays the weak milestone at its start and excludes it.
            (strong,) = self._collect(thresholds, end, end + timedelta(minutes=1))

        assert (weak.detected_at, weak.actual, weak.confidence) == (
            end,
            10,
            0.5,
        )
        assert (strong.detected_at, strong.actual, strong.confidence) == (
            end + timedelta(minutes=1),
            11,
            0.9,
        )
        assert weak.series_key == strong.series_key
        assert weak.start == strong.start == start

    def test_daily_thresholds_scale_with_service_audience(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        day = day_of(start)
        audience = {Service(self.project.id, "prod"): 240.0}
        thresholds = NewFailureThresholds({day: audience, day + timedelta(days=1): audience})
        group = self._group(start)
        for i in range(10):
            self._error(group, f"user-{i}", start)
        for i in range(10, 12):
            self._error(group, f"user-{i}", start + timedelta(minutes=1))

        weak, strong = self._collect(thresholds, start, start + timedelta(minutes=2))

        # 5% of the median hourly audience, 240 users, sets the bar at 12.
        assert (weak.detected_at, weak.actual, weak.expected) == (
            start + timedelta(minutes=1),
            10,
            12.0,
        )
        assert (strong.detected_at, strong.actual, strong.expected) == (
            start + timedelta(minutes=2),
            12,
            12.0,
        )

    def test_merges_groups_with_one_title_and_counts_shared_users_once(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        first = self._group(start)
        second = self._group(start + timedelta(minutes=1))
        self._group(start, message="Unrelated failure")
        for i in range(6):
            self._error(first, f"user-{i}", start)
        for i in range(6, 10):
            self._error(second, f"user-{i}", start + timedelta(minutes=1))
        # A user already counted through the first group is not a new user.
        self._error(second, "user-0", start + timedelta(minutes=2))

        (episode,) = self._collect(
            {Service(self.project.id, "prod"): 11.0}, start, start + timedelta(minutes=3)
        )

        assert episode.series_key.dim_value == str(first.id)
        assert episode.issue_ids == (first.id, second.id)
        assert (episode.detected_at, episode.actual, episode.confidence) == (
            start + timedelta(minutes=2),
            10,
            0.5,
        )

    def test_late_event_is_observed_when_received(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        group = self._group(start - timedelta(minutes=10))
        for i in range(9):
            self._error(group, f"user-{i}", start - timedelta(minutes=10))
        # Buffered on the client: it happened early but reached Sentry after start.
        self._error(
            group,
            "user-late",
            start - timedelta(minutes=9),
            received=start + timedelta(seconds=20),
        )

        # The run that closed before the event arrived could not have seen it.
        assert self._collect({}, start - timedelta(minutes=1), start) == []
        (episode,) = self._collect({}, start, start + timedelta(minutes=1))

        assert episode.detected_at == start + timedelta(minutes=1)
        assert episode.actual == episode.expected == 10
        assert episode.start == start - timedelta(minutes=10)

    def test_late_event_alone_is_observed_in_an_otherwise_silent_window(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=1)
        onset = start - timedelta(minutes=30)
        group = self._group(onset)
        for i in range(9):
            self._error(group, f"user-{i}", onset)
        # The only error received in the window happened 25 minutes earlier.
        self._error(group, "user-late", onset + timedelta(minutes=5), received=start)
        # Counted by event time, the window has no errors at all.
        window_rows = collect(self.organization, [self.project], start, end, "1m")
        assert not any(row.value for row in window_rows if row.key.signal == Signal.ERRORS)

        (episode,) = self._collect({Service(self.project.id, "prod"): 10.0}, start, end)

        assert episode.series_key.env == "prod"
        assert episode.detected_at == end
        assert episode.actual == 10

    def test_late_errors_do_not_move_the_episode(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        onset = start - timedelta(minutes=5)
        group = self._group(onset)
        for i in range(10):
            self._error(group, f"user-{i}", onset)
        thresholds = {Service(self.project.id, "prod"): 12.0}
        (weak,) = self._collect(thresholds, onset, start)

        # A crash sent on a later app launch, and an error from a device whose
        # clock is days behind. Ingestion moves first_seen back for each.
        self._error(
            group, "user-late", onset - timedelta(minutes=30), received=start + timedelta(seconds=5)
        )
        self._error(
            group, "user-skewed", onset - timedelta(days=2), received=start + timedelta(seconds=5)
        )
        self._error(group, "user-11", start + timedelta(seconds=5))
        group.update(first_seen=onset - timedelta(days=2))
        (strong,) = self._collect(thresholds, start, start + timedelta(minutes=1))

        assert weak.series_key == strong.series_key
        assert weak.start == strong.start == onset
        # The skewed error happened before the report delay allows, so it does not count.
        assert (strong.detected_at, strong.actual, strong.confidence) == (
            start + timedelta(minutes=1),
            12,
            0.9,
        )

    def test_title_comes_from_each_groups_first_error(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        first = self._group(start)
        second = self._group(start + timedelta(minutes=1))
        for i in range(5):
            self._error(first, f"user-{i}", start)
        for i in range(5, 10):
            self._error(second, f"user-{i}", start + timedelta(minutes=1))
        # The latest error's title carries variable data; the issue's first title does not.
        self._error(
            first, "user-0", start + timedelta(minutes=2), title="Checkout failed for user-0"
        )
        # Ingestion makes the latest error's title the issue's title.
        first.update(message="Checkout failed for user-0", data={})

        (episode,) = self._collect(
            {Service(self.project.id, "prod"): 11.0}, start, start + timedelta(minutes=3)
        )

        assert episode.series_key.dim_value == str(first.id)
        assert episode.issue_ids == (first.id, second.id)
        assert (episode.detected_at, episode.actual) == (start + timedelta(minutes=2), 10)

    def test_errors_stamped_after_the_interval_cross_by_receive_time(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=1)
        # The device clock runs ahead: errors are stamped after the interval ends.
        stamped = end + timedelta(seconds=30)
        group = self._group(stamped)
        for i in range(10):
            self._error(group, f"user-{i}", stamped, received=start + timedelta(seconds=20))

        (episode,) = self._collect({Service(self.project.id, "prod"): 10.0}, start, end)

        assert (episode.start, episode.detected_at, episode.actual) == (start, end, 10)

    def test_quick_regression_starts_a_new_episode(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        regressed_at = start - timedelta(minutes=5)
        group = self._group(start - timedelta(days=3))
        # Its last errors before it was resolved are still in the discovery scan.
        for i in range(10):
            self._error(group, f"old-user-{i}", regressed_at - timedelta(minutes=40))
        group.update(
            status=GroupStatus.UNRESOLVED,
            substatus=GroupSubStatus.REGRESSED,
            active_at=regressed_at,
            last_seen=start,
        )
        for i in range(9):
            self._error(group, f"user-{i}", regressed_at)
        # A new group with the same title joins the regression's episode.
        member = self._group(start)
        self._error(member, "user-9", start + timedelta(seconds=5))

        (episode,) = self._collect(
            {Service(self.project.id, "prod"): 10.0}, start, start + timedelta(minutes=1)
        )

        assert episode.series_key.dim_value == str(group.id)
        assert episode.issue_ids == (group.id, member.id)
        # Users from before the regression do not count toward the new episode.
        assert (episode.start, episode.detected_at, episode.actual) == (
            regressed_at,
            start + timedelta(minutes=1),
            10,
        )

    def test_regression_after_the_scan_does_not_fail_the_run(self) -> None:
        start = before_now(minutes=20).replace(second=0, microsecond=0)
        end = start + timedelta(minutes=1)
        # A run closes minutes behind the clock, so a group can regress after
        # the last event time the run scans.
        regressed_at = end + new_failures._MAX_FUTURE_SKEW + timedelta(seconds=42)
        regressed = self._group(start - timedelta(days=3), "Payment failed")
        regressed.update(
            status=GroupStatus.UNRESOLVED,
            substatus=GroupSubStatus.REGRESSED,
            active_at=regressed_at,
            last_seen=regressed_at,
        )
        group = self._group(start)
        for i in range(10):
            self._error(group, f"user-{i}", start)

        (episode,) = self._collect({Service(self.project.id, "prod"): 10.0}, start, end)

        assert episode.issue_ids == (group.id,)
        assert (episode.start, episode.detected_at, episode.actual) == (start, end, 10)
