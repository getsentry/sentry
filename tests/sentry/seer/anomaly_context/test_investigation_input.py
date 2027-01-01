"""Exercise the anomaly context sent to Seer against real errors, spans and changes."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, cast
from unittest.mock import patch

import meteorjson as orjson
from urllib3.response import HTTPResponse

from sentry.anomaly_detection.contracts import ChangeType, Metric, SeriesKey, Signal, as_minute
from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence
from sentry.anomaly_detection.evaluation.series import build
from sentry.anomaly_detection.inputs.measurements import collect, series_query
from sentry.api.endpoints.timeseries import INGESTION_DELAY
from sentry.auth.access import ServiceAccountAccess
from sentry.investigations.services.anomaly import (
    AnomalyInput,
    start_detector_investigation_workflow,
)
from sentry.models.project import Project
from sentry.seer.anomaly_context.context import AnomalyContext, get_anomaly_context
from sentry.services.eventstore.models import Event
from sentry.testutils.cases import SnubaTestCase, SpanTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.utils.snuba import SnubaError

_READ_SCOPES = ("org:read", "event:read", "project:read")


class TestDetectorContext(TestCase, SnubaTestCase, SpanTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.start = before_now(minutes=10).replace(second=0, microsecond=0)
        self.production = self.create_environment(project=self.project, name="production")
        self.other = self.create_project(organization=self.organization)

    def test_rate_uses_only_the_triggering_project_and_environment(self) -> None:
        self._error(environment="production")
        self._error(environment="production", offset=-400)
        self._error(environment="staging")
        self._error(project=self.other, environment="production")
        self._requests()

        # Compare the same two minutes with ADv2, including one with no requests.
        detector = build(
            collect(
                self.organization,
                [self.project],
                self.start,
                self.start + timedelta(minutes=2),
                "1m",
            )
        )
        key = SeriesKey(self.project.id, "production", Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)
        start = as_minute(self.start)
        next_minute = as_minute(start + timedelta(minutes=1))
        context = self._context(Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)

        firing, errors, requests, _ = context["series"]
        assert firing["incident_values"][:2] == [detector[key][start], detector[key][next_minute]]
        assert errors["incident_peak"] == 1
        assert errors["incident_samples"] is None
        assert errors["earlier_bursts"]["count"] == 1
        assert errors["baseline_max"] == 0
        assert requests["incident_peak"] == 2

    def test_grouped_failures_use_the_literal_row_and_break_down_across_rows(self) -> None:
        endpoint = 'GET /check*"out'
        other = 'GET /checkXX"out'
        self._requests(endpoint)
        self._requests(other)
        # Requests without a status are neither successes nor failures.
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"environment": "production", "transaction": "no status"},
                    },
                    start_ts=self.start,
                    duration=50,
                )
            ]
        )

        context = self._context(Signal.ENDPOINTS, Metric.FAILURE_RATE, endpoint)

        failures, requests, latency, median, all_endpoints = context["series"]
        assert failures["incident_values"][:2] == [0.5, None]
        assert failures["incident_samples"] == 2
        assert requests["incident_peak"] == 2
        assert latency["incident_mean"] == 50
        assert latency["last_15m_samples"] == 2
        assert median["incident_mean"] == 50
        assert "group_by" not in all_endpoints["series"]
        assert all_endpoints["incident_samples"] == 5
        by_field = {part["field"]: part["rows"] for part in context["breakdowns"]}
        assert {row["value"]: row["incident_share"] for row in by_field["transaction"]} == {
            endpoint: 0.5,
            other: 0.5,
        }
        # One of the two stored requests failed.
        [release] = by_field["release"]
        assert (release["incident"], release["incident_samples"]) == (1, 1)

    def test_breakdowns_find_earlier_bursts_of_the_same_value(self) -> None:
        for offset in (-300, 0):
            self._error(environment="production", offset=offset)
            self._error(environment="production", offset=offset, release="v1")
        self._error(environment="production", release="v2")
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"environment": "production", **tags},
                    },
                    start_ts=self.start + timedelta(minutes=offset, seconds=10),
                    duration=50,
                )
                for tags, offset in (
                    ({}, -300),
                    ({}, 0),
                    ({"release": "v1"}, -300),
                    ({"release": "v1"}, 0),
                    ({"release": "v2"}, 0),
                )
            ]
        )

        for signal in (Signal.ERRORS, Signal.REQUESTS):
            context = self._context(signal, Metric.COUNT)
            [releases] = [part for part in context["breakdowns"] if part["field"] == "release"]
            rows = {row["value"]: row for row in releases["rows"]}
            assert {
                value: (row["incident"], row["baseline"], row["preceding_24h_share"])
                for value, row in rows.items()
            } == {None: (1, 0, 0.5), "v1": (1, 0, 0.5), "v2": (1, 0, 0)}
            assert {value: row["earlier_bursts"]["count"] for value, row in rows.items()} == {
                None: 1,
                "v1": 1,
                "v2": 0,
            }

    def test_breakdowns_keep_the_five_most_common_values(self) -> None:
        counts = {f"v{count}": count for count in range(1, 7)}
        for release, count in counts.items():
            for _ in range(count):
                self._error(environment="production", release=release)
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"environment": "production", "release": release},
                    },
                    start_ts=self.start,
                    duration=50,
                )
                for release, count in counts.items()
                for _ in range(count)
            ]
        )
        del counts["v1"]

        for signal in (Signal.ERRORS, Signal.REQUESTS):
            context = self._context(signal, Metric.COUNT)
            [releases] = [part for part in context["breakdowns"] if part["field"] == "release"]
            assert {row["value"]: row["incident"] for row in releases["rows"]} == counts

    def test_failed_requests_are_divided_by_all_requests(self) -> None:
        self._requests()
        context = self._context(Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST)
        firing = context["series"][0]
        assert firing["incident_peak"] == 0.5

    def test_untagged_errors_and_requests_do_not_include_named_environments(self) -> None:
        self._error()
        self._error(environment="production")
        self._requests()
        self.store_spans([self.create_span({"is_segment": True}, start_ts=self.start, duration=50)])

        context = self._context(Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST, environment="")

        firing, errors, requests, _ = context["series"]
        assert (errors["incident_peak"], requests["incident_peak"], firing["incident_peak"]) == (
            1,
            1,
            1,
        )

    def test_distinct_users_in_the_firing_release_or_issue(self) -> None:
        event = self._error(
            message="First", environment="production", release="v1", user={"id": "one"}
        )
        self._error(message="First", environment="production", release="v1", user={"id": "one"})
        self._error(message="Second", environment="production", release="v1", user={"id": "two"})
        self._error(message="Second", environment="production", release="v2", user={"id": "three"})

        release = self._context(Signal.ERRORS_BY_RELEASE, Metric.COUNT_UNIQUE_USER, "v1")
        issue = self._context(Signal.NEW_ISSUE, Metric.COUNT_UNIQUE_USER, str(event.group_id))

        assert release["series"][0]["incident_peak"] == 2
        assert release["series"][0]["incident_unique_users"] == 2
        assert issue["series"][0]["incident_peak"] == 1
        assert issue["series"][0]["incident_unique_users"] == 1
        *_, errors, all_releases = (part for part in release["series"] if "without" not in part)
        assert (errors["series"]["aggregate"], errors["incident_peak"]) == ("count()", 3)
        assert "group_by" not in all_releases["series"]
        assert all_releases["incident_unique_users"] == 3
        # Breakdowns count events across releases, even when the firing metric counts users.
        by_field = {part["field"]: part["rows"] for part in release["breakdowns"]}
        assert {row["value"]: row["incident"] for row in by_field["release"]} == {"v1": 3, "v2": 1}

    def test_release_matches_literally_and_empty_selects_errors_without_one(self) -> None:
        self._error(environment="production")
        self._error(environment="production", release="v*1")
        self._error(environment="production", release="vX1")

        for release in ("", "v*1"):
            firing = self._context(Signal.ERRORS_BY_RELEASE, Metric.COUNT, release)["series"][0]
            assert firing["incident_peak"] == 1

    def test_firing_series_is_also_measured_without_its_top_transaction_and_user(self) -> None:
        for transaction, user in (("/busy*", "one"), ("/busy*", "one"), ("/busyX", "two")):
            self._error(environment="production", transaction=transaction, user={"id": user})
        # Errors without a user are the largest group, but they aren't one source.
        for _ in range(3):
            self._error(environment="production", transaction="/busy*")
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"environment": "production", "transaction": transaction},
                    },
                    start_ts=self.start,
                    duration=50,
                )
                for transaction in ("/busy*", "/busy*", "/busyX")
            ]
        )

        errors = self._context(Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST)["series"]
        requests = self._context(Signal.REQUESTS, Metric.COUNT)["series"]

        # A rate is measured as its own events, so the remaining errors can be counted.
        assert [
            (part["without"], part["incident_peak"]) for part in errors if "without" in part
        ] == [
            ({"field": "transaction", "value": "/busy*"}, 1),
            ({"field": "user.id", "value": "one"}, 4),
        ]
        assert [
            (part["without"], part["incident_peak"]) for part in requests if "without" in part
        ] == [({"field": "transaction", "value": "/busy*"}, 1)]

    def test_series_that_fired_on_one_transaction_is_not_measured_without_it(self) -> None:
        self._requests("GET /checkout")

        series = self._context(Signal.ENDPOINTS, Metric.FAILURE_RATE, "GET /checkout")["series"]

        assert all("without" not in part for part in series)

    def test_failed_user_count_keeps_the_minute_series(self) -> None:
        self._error(environment="production", user={"id": "one"})
        with patch(
            "sentry.seer.anomaly_context.snuba_measurements.SnubaMeasurements.error_count",
            side_effect=SnubaError,
        ):
            firing = self._context(Signal.ERRORS, Metric.COUNT_UNIQUE_USER)["series"][0]
        assert firing["incident_peak"] == 1
        assert "incident_unique_users" not in firing

    def test_account_without_read_scopes_gets_no_issue_or_release_details(self) -> None:
        event = self._error(environment="production")
        self.create_release(project=self.project, environments=[self.production], version="v1")
        changes = {part["kind"]: part for part in self._context()["nearby_changes"]}
        [issue] = changes["new_issues"]["changes"]
        assert issue["id"] == str(event.group_id)
        assert changes["releases"]["changes"]["latest"] == "v1"

        narrowed = self._context(scopes=("org:read",))

        assert narrowed["series"][0]["incident_peak"] == 1
        assert {part["kind"]: part["error"] for part in narrowed["nearby_changes"]} == {
            "deploys": "PermissionDenied",
            "releases": "PermissionDenied",
            "new_issues": "PermissionDenied",
            "feature_flags": None,
        }

    def test_failed_reads_leave_the_rest_of_the_context(self) -> None:
        # Reading errors needs the environment's record. Reading spans doesn't.
        context = self._context(environment="unknown")

        errors, _, requests, _ = context["series"]
        assert errors["error"] == "DoesNotExist"
        assert requests["ok"]
        assert all(not part["ok"] for part in context["breakdowns"])
        assert {part["kind"]: part["ok"] for part in context["nearby_changes"]} == {
            "deploys": True,
            "releases": False,
            "new_issues": False,
            "feature_flags": True,
        }

    def test_the_unfinished_minute_is_left_out(self) -> None:
        self._error(environment="production")
        for _ in range(3):
            self._error(environment="production", offset=10)

        errors = self._context()["series"][0]

        assert errors["incident_peak"] == 1
        assert len(errors["incident_values"]) <= 10

    def test_the_unfinished_minute_does_not_choose_the_top_values(self) -> None:
        releases = [(f"v{i}", 0) for i in range(5)] + [("late", 10)] * 3
        for release, offset in releases:
            self._error(environment="production", release=release, offset=offset)
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"environment": "production", "release": release},
                    },
                    start_ts=self.start + timedelta(minutes=offset),
                    duration=50,
                )
                for release, offset in releases
            ]
        )

        for signal in (Signal.ERRORS, Signal.REQUESTS):
            context = self._context(signal, Metric.COUNT)
            [breakdown] = [part for part in context["breakdowns"] if part["field"] == "release"]
            assert {row["value"] for row in breakdown["rows"]} == {f"v{i}" for i in range(5)}

    def test_no_top_values_before_the_first_complete_minute(self) -> None:
        self.start = before_now(minutes=0).replace(second=0, microsecond=0)
        self._error(environment="production", release="v1")

        [breakdown] = [part for part in self._context()["breakdowns"] if part["field"] == "release"]

        assert (breakdown["ok"], breakdown["rows"]) == (True, [])

    def test_the_row_limit_does_not_cut_off_minutes(self) -> None:
        for offset in range(5):
            self._error(environment="production", offset=offset)

        # A shorter baseline and limit stand in for days of errors in every minute.
        with (
            patch("sentry.seer.anomaly_context.incident_windows._DAY", timedelta(minutes=2)),
            patch("sentry.seer.anomaly_context.snuba_measurements._MAX_ROWS", 3),
        ):
            assert self._context()["series"][0]["incident_values"][:5] == [1] * 5

    def test_history_outside_retention_is_not_reported_as_a_day_of_zero_traffic(self) -> None:
        with self.options({"system.event-retention-days": 1}):
            assert self._read() is None

    def test_old_replay_has_no_context(self) -> None:
        self.start -= timedelta(days=8)
        assert self._read() is None

    @with_feature("organizations:investigations")
    def test_investigation_input_includes_the_context(self) -> None:
        for offset, user in [(-1, "before"), (0, "a"), (0, "b"), (1, "a"), (1, "c"), (2, "late")]:
            self._error(environment="production", user={"id": user}, offset=offset)
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization,
                project_ids=[self.project.id],
                scope_list=[*_READ_SCOPES, "seer:write"],
            )

        # The third minute ends exactly at the ingestion cutoff and is still incomplete.
        with (
            freeze_time(self.start + timedelta(minutes=3, seconds=INGESTION_DELAY)),
            patch(
                "sentry.investigations.services.workflow_client.make_signed_seer_api_request",
                return_value=HTTPResponse(status=200, body=b"{}"),
            ) as send,
        ):
            assert start_detector_investigation_workflow(
                organization=self.organization,
                service_account_id=account.id,
                project=self.project,
                workflow="anomaly_verification_then_full",
                request_id="request",
                input=AnomalyInput(
                    type="anomaly",
                    detectorId=3,
                    projectIds=[self.project.id],
                    environment="production",
                    groupKey="group",
                    urgency="medium",
                    detectedAt=self.start.isoformat(),
                    evidence=self._evidence(Signal.ERRORS, Metric.COUNT_UNIQUE_USER),
                ),
            )

        sent = orjson.loads(send.call_args.kwargs["body"])["input"]
        assert sent["detectorId"] == 3
        assert sent["evidence"]["changeType"] == "spike"
        firing = sent["anomalyContext"]["series"][0]
        assert firing["incidentValues"] == [2, 2]
        assert firing["incidentUniqueUsers"] == 3
        assert "nearbyChanges" in sent["anomalyContext"]
        assert all(
            "significance" not in comparison for comparison in sent["anomalyContext"]["series"]
        )

    def _context(
        self,
        signal: Signal = Signal.ERRORS,
        metric: Metric = Metric.COUNT,
        dimension: str = "",
        *,
        environment: str = "production",
        scopes: tuple[str, ...] = _READ_SCOPES,
    ) -> dict[str, Any]:
        context = self._read(signal, metric, dimension, environment=environment, scopes=scopes)
        assert context is not None
        return cast(dict[str, Any], context)

    def _read(
        self,
        signal: Signal = Signal.ERRORS,
        metric: Metric = Metric.COUNT,
        dimension: str = "",
        *,
        environment: str = "production",
        scopes: tuple[str, ...] = _READ_SCOPES,
    ) -> AnomalyContext | None:
        return get_anomaly_context(
            organization=self.organization,
            project=self.project,
            access=ServiceAccountAccess(
                service_account_id=1,
                organization_id=self.organization.id,
                scopes=scopes,
                all_projects=True,
            ),
            environment=environment,
            evidence=self._evidence(signal, metric, dimension, environment),
        )

    def _evidence(
        self,
        signal: Signal = Signal.ERRORS,
        metric: Metric = Metric.COUNT,
        dimension: str = "",
        environment: str = "production",
    ) -> AnomalyEvidence:
        key = SeriesKey(self.project.id, environment, signal, metric, dimension)
        return AnomalyEvidence(
            signal=signal,
            change_type=ChangeType.SPIKE,
            started_at=self.start.isoformat(),
            metric=metric,
            dimension_value=dimension,
            series=series_query(key),
        )

    def _error(self, *, project: Project | None = None, offset: int = 0, **data: object) -> Event:
        return self.store_event(
            data={
                "message": "Failure",
                "timestamp": (self.start + timedelta(minutes=offset)).isoformat(),
                **data,
            },
            project_id=(project or self.project).id,
        )

    def _requests(self, endpoint: str = "GET /checkout") -> None:
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {
                            "environment": env,
                            "transaction": endpoint,
                            "status": status,
                            "release": "v1",
                        },
                        "measurements": {"http.response.status_code": {"value": code}},
                    },
                    start_ts=self.start + timedelta(minutes=offset, seconds=10),
                    duration=50,
                )
                for env, status, code, offset in (
                    ("production", "internal_error", 503, 0),
                    ("production", "ok", 200, 0),
                    ("staging", "internal_error", 503, 0),
                    ("production", "ok", 200, -5),
                )
            ]
        )
