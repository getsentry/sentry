"""Session health monitors (marker alerts and SLOs) with the sessions dataset mocked: these never
touch ClickHouse, and the issue platform producer is patched."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.urls import reverse

from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.issues.status_change_message import StatusChangeMessage
from sentry.models.group import GroupStatus
from sentry.search.eap.sessions.state import ACTIVE_LOOKBACK, FALLBACK_OPTION
from sentry.sessions_v2.grouptype import SessionHealthGroupType
from sentry.sessions_v2.models import HealthMarker, SessionSloStatus
from sentry.sessions_v2.monitors import (
    Baseline,
    Cohort,
    MonitorConfig,
    anomaly_z,
    burn_rate,
    evaluate_monitor,
    fetch_cohorts,
    is_due,
    monitor_config,
    run_session_health_monitor,
    seasonal_baseline,
)
from sentry.sessions_v2.tasks import schedule_session_health_monitors
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers.options import override_options
from sentry.workflow_engine.models import DataConditionGroup, Detector
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.types import DetectorPriorityLevel

MODULE = "sentry.sessions_v2.monitors"
FEATURE = "organizations:sessions-v2"
PRODUCE = (
    "sentry.workflow_engine.handlers.detector_outcome.issue_platform.produce_occurrence_to_kafka"
)
NOW = datetime(2024, 12, 21, 12, 0, tzinfo=UTC)
CHECKOUT = "flags.new_checkout:true session.errors:>0"


def rows(by_window: dict[timedelta, list[dict[str, Any]]]) -> Any:
    """Answers run_table_query by the length of the window asked for."""

    def run(*, params: Any, selected_columns: list[str], **kwargs: Any) -> Any:
        length = params.end - params.start
        data = by_window.get(length, [])
        return {"data": [{k: v for k, v in row.items() if k in selected_columns} for row in data]}

    return run


Window = tuple[datetime, datetime]
HOUR = timedelta(hours=1)
CURRENT: Window = (NOW - HOUR, NOW)
FLAT_WEEK: Window = (NOW - HOUR - timedelta(days=7), NOW - HOUR)


def same_hour(weeks_back: int) -> Window:
    return (NOW - HOUR - timedelta(weeks=weeks_back), NOW - timedelta(weeks=weeks_back))


def rows_by_window(by_window: dict[Window, list[dict[str, Any]]]) -> Any:
    """Answers run_table_query by the start and end of the window asked for."""

    def run(*, params: Any, selected_columns: list[str], **kwargs: Any) -> Any:
        data = by_window.get((params.start, params.end), [])
        return {"data": [{k: v for k, v in row.items() if k in selected_columns} for row in data]}

    return run


class MonitorTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        # These check the monitors' logic on the rows the dataset returns; LastStateCohortsTest
        # checks what they read from the sessions' last state.
        fallback = override_options({FALLBACK_OPTION: True})
        fallback.__enter__()
        self.addCleanup(fallback.__exit__, None, None, None)
        self.marker = HealthMarker.objects.create(
            organization=self.organization, name="Checkout failed", query=CHECKOUT
        )
        patcher = patch(PRODUCE)
        self.produce: MagicMock = patcher.start()
        self.addCleanup(patcher.stop)

    def monitor(
        self, config: dict[str, Any], conditions: Sequence[tuple[str, float, int]]
    ) -> Detector:
        group = DataConditionGroup.objects.create(
            logic_type=DataConditionGroup.Type.ANY, organization_id=self.organization.id
        )
        for type, comparison, result in conditions:
            DataCondition.objects.create(
                type=type, comparison=comparison, condition_result=result, condition_group=group
            )
        return Detector.objects.create(
            project=self.project,
            type=SessionHealthGroupType.slug,
            name="Checkout",
            config=config,
            workflow_condition_group=group,
        )

    def sent(self) -> list[IssueOccurrence | StatusChangeMessage]:
        out = [
            call.kwargs["occurrence"] or call.kwargs["status_change"]
            for call in self.produce.call_args_list
        ]
        self.produce.reset_mock()
        return out


THRESHOLD = [
    (Condition.GREATER, 0.05, DetectorPriorityLevel.HIGH),
    (Condition.LESS_OR_EQUAL, 0.05, DetectorPriorityLevel.OK),
]


class MarkerAlertTest(MonitorTestCase):
    def test_threshold_per_cohort_opens_and_resolves(self) -> None:
        column = f"marker_rate(`{CHECKOUT}`)"
        detector = self.monitor(
            {
                "kind": "alert",
                "metric": "marker_rate",
                "marker_id": str(self.marker.id),
                "group_by": "browser.name",
                "detection": "static",
                "time_window": 3600,
            },
            THRESHOLD,
        )
        bad = [
            {"browser.name": "Safari", "count_unique(session.id)": 40, column: 0.25},
            {"browser.name": "Chrome", "count_unique(session.id)": 200, column: 0.01},
            # Too few sessions to judge.
            {"browser.name": "Opera", "count_unique(session.id)": 3, column: 1.0},
        ]
        with patch(f"{MODULE}.Sessions.run_table_query") as query:
            query.side_effect = rows({timedelta(hours=1): bad})
            packet = run_session_health_monitor(detector, NOW)
        assert packet is not None
        assert set(packet.cohorts) == {"Safari", "Chrome"}
        call = query.call_args.kwargs
        assert call["selected_columns"] == ["browser.name", "count_unique(session.id)", column]
        assert call["sampling_mode"] == "HIGHEST_ACCURACY"

        (opened,) = self.sent()
        assert isinstance(opened, IssueOccurrence)
        assert opened.type is SessionHealthGroupType
        assert opened.issue_title == "Session health: Checkout"
        assert "Checkout failed 25.00% for browser.name=Safari (40 sessions)" == opened.subtitle
        assert opened.evidence_data["cohort"] == "Safari"

        good = [{"browser.name": "Safari", "count_unique(session.id)": 40, column: 0.02}]
        with patch(
            f"{MODULE}.Sessions.run_table_query", side_effect=rows({timedelta(hours=1): good})
        ):
            run_session_health_monitor(detector, NOW + timedelta(minutes=5))
        (resolved,) = self.sent()
        assert isinstance(resolved, StatusChangeMessage)
        assert resolved.new_status == GroupStatus.RESOLVED
        assert resolved.fingerprint == opened.fingerprint

    def test_anomaly_is_signed_so_positive_is_worse(self) -> None:
        detector = self.monitor(
            {"kind": "alert", "metric": "healthy_rate", "detection": "anomaly"},
            [(Condition.GREATER, 3, DetectorPriorityLevel.HIGH)],
        )
        current = [{"count_unique(session.id)": 100, "healthy_rate()": 0.7}]
        week = [{"count_unique(session.id)": 175, "healthy_rate()": 0.97}]
        windows = {CURRENT: current} | {same_hour(w): week for w in range(1, 5)}
        with patch(
            f"{MODULE}.Sessions.run_table_query", side_effect=rows_by_window(windows)
        ) as query:
            packet = evaluate_monitor(detector, NOW)
        value = packet.cohorts[None]
        # Healthy dropped, so the score is positive.
        assert value.value > 3
        assert value.expected is not None and value.expected.kind == "seasonal"
        assert value.expected.weeks == 4
        assert round(value.expected.rate, 4) == 0.97
        # The current hour and the same hour in each of the 4 weeks before; no flat read.
        assert query.call_count == 5

    def test_anomaly_compares_the_same_time_of_week(self) -> None:
        """Monday 09:00 is always busier with failing logins than Sunday night: a flat 7-day
        rate calls every Monday morning an anomaly, the same hour of past weeks doesn't."""
        detector = self.monitor(
            {
                "kind": "alert",
                "metric": "marker_rate",
                "marker_id": str(self.marker.id),
                "detection": "anomaly",
            },
            [(Condition.GREATER, 3, DetectorPriorityLevel.HIGH)],
        )
        column = f"marker_rate(`{CHECKOUT}`)"
        windows = {CURRENT: [{"count_unique(session.id)": 400, column: 0.10}]}
        for w, rate in zip(range(1, 5), (0.09, 0.11, 0.10, 0.095)):
            windows[same_hour(w)] = [{"count_unique(session.id)": 400, column: rate}]
        # The week before, quiet hours and all, averages 2%.
        windows[FLAT_WEEK] = [{"count_unique(session.id)": 30_000, column: 0.02}]
        with patch(
            f"{MODULE}.Sessions.run_table_query", side_effect=rows_by_window(windows)
        ) as query:
            packet = run_session_health_monitor(detector, NOW)
        assert packet is not None
        assert abs(packet.cohorts[None].value) < 1
        assert self.sent() == []
        # Every cohort had its past weeks: the flat week wasn't read.
        assert (FLAT_WEEK[0], FLAT_WEEK[1]) not in {
            (c.kwargs["params"].start, c.kwargs["params"].end) for c in query.call_args_list
        }

    def test_anomaly_falls_back_to_the_flat_week_for_a_sparse_cohort(self) -> None:
        detector = self.monitor(
            {
                "kind": "alert",
                "metric": "healthy_rate",
                "detection": "anomaly",
                "group_by": "browser.name",
            },
            [(Condition.GREATER, 3, DetectorPriorityLevel.HIGH)],
        )
        windows: dict[Window, list[dict[str, Any]]] = {
            CURRENT: [
                {"browser.name": "Chrome", "count_unique(session.id)": 200, "healthy_rate()": 0.98},
                # New this week: no past Monday mornings.
                {"browser.name": "Arc", "count_unique(session.id)": 60, "healthy_rate()": 0.6},
                # Nothing to compare with anywhere.
                {"browser.name": "Lynx", "count_unique(session.id)": 30, "healthy_rate()": 0.5},
            ]
        }
        for w in range(1, 5):
            windows[same_hour(w)] = [
                {"browser.name": "Chrome", "count_unique(session.id)": 200, "healthy_rate()": 0.98}
            ]
        windows[FLAT_WEEK] = [
            {"browser.name": "Arc", "count_unique(session.id)": 500, "healthy_rate()": 0.97},
        ]
        with patch(f"{MODULE}.Sessions.run_table_query", side_effect=rows_by_window(windows)):
            packet = evaluate_monitor(detector, NOW)
        assert set(packet.cohorts) == {"Chrome", "Arc"}
        arc = packet.cohorts["Arc"]
        assert arc.expected is not None and arc.expected.kind == "flat"
        assert arc.value > 3
        chrome = packet.cohorts["Chrome"]
        assert chrome.expected is not None and chrome.expected.kind == "seasonal"
        assert abs(chrome.value) < 1

    def test_deleted_marker_skips_the_monitor(self) -> None:
        detector = self.monitor(
            {"kind": "alert", "metric": "marker_rate", "marker_id": "999999"}, THRESHOLD
        )
        with patch(f"{MODULE}.Sessions.run_table_query") as query:
            assert run_session_health_monitor(detector, NOW) is None
        query.assert_not_called()
        assert self.sent() == []

    def test_classifier_rate_is_out_of_sessions_looked_at(self) -> None:
        detector = self.monitor(
            {"kind": "alert", "metric": "classifier_rate", "classifier": "user_frustrated"},
            THRESHOLD,
        )
        matched = "count_unique_if(`classifier.user_frustrated:true`,session.id)"
        looked = "count_unique_if(`has:classifier.user_frustrated`,session.id)"
        data = [{"count_unique(session.id)": 500, matched: 10, looked: 40}]
        with patch(
            f"{MODULE}.Sessions.run_table_query", side_effect=rows({timedelta(hours=1): data})
        ):
            packet = evaluate_monitor(detector, NOW)
        assert packet.cohorts[None].current == Cohort(40, 10)
        assert packet.cohorts[None].value == 0.25


class SeasonalBaselineTest(TestCase):
    def test_sparse_cohort_is_shrunk_toward_the_prior(self) -> None:
        prior = Cohort(10_000, 500)  # 5% across every cohort
        # 0 of 6 sessions over 3 weeks: on its own, an expected 0% makes any hit an anomaly.
        weeks = [Cohort(2, 0), Cohort(2, 0), Cohort(2, 0), None]
        expected = seasonal_baseline(weeks, Cohort(100, 4), prior, min_sessions=20)
        # Too few sessions for the seasonal baseline: the flat week, shrunk toward 5%.
        assert expected is not None and expected.kind == "flat"
        assert round(expected.rate, 4) == round((4 + 20 * 0.05) / 120, 4)
        # One failure in 25 sessions now is not an anomaly.
        z = anomaly_z(Cohort(25, 1), expected)
        assert z is not None and z < 1

    def test_too_little_anywhere_is_not_evaluated(self) -> None:
        assert seasonal_baseline([Cohort(3, 0), None, None, None], None, None, 20) is None
        assert seasonal_baseline([None] * 4, Cohort(5, 0), None, 20) is None

    def test_week_to_week_movement_widens_the_band(self) -> None:
        steady = [Cohort(1000, 100)] * 4
        noisy = [Cohort(1000, 50), Cohort(1000, 150), Cohort(1000, 60), Cohort(1000, 140)]
        steady_base = seasonal_baseline(steady, None, None, 20)
        noisy_base = seasonal_baseline(noisy, None, None, 20)
        assert steady_base is not None and noisy_base is not None
        assert steady_base.week_variance == 0
        assert noisy_base.week_variance > 0
        now = Cohort(1000, 140)
        steady_z = anomaly_z(now, steady_base)
        noisy_z = anomaly_z(now, noisy_base)
        assert steady_z is not None and noisy_z is not None
        # 14% against a steady 10% is far out; against a rate that swings 5–15%, it isn't.
        assert steady_z > 3 > noisy_z

    def test_anomaly_z(self) -> None:
        base = Baseline(kind="seasonal", rate=0.1, sessions=4000, weeks=4)
        z = anomaly_z(Cohort(400, 80), base)
        assert z is not None and z > 6
        assert anomaly_z(Cohort(0, 0), base) is None


class SloTest(MonitorTestCase):
    def slo(self, **config: Any) -> Detector:
        return self.monitor(
            {
                "kind": "slo",
                "metric": "healthy_rate",
                "objective": 0.995,
                "time_window": 3600,
                **config,
            },
            [
                (Condition.GREATER_OR_EQUAL, 14.4, DetectorPriorityLevel.HIGH),
                (Condition.LESS, 14.4, DetectorPriorityLevel.OK),
            ],
        )

    def test_burn_rate(self) -> None:
        detector = self.slo()
        config = monitor_config(detector)
        # 99% healthy against a 99.5% objective spends the budget twice as fast.
        assert round(burn_rate(Cohort(100, 99), config), 4) == 2
        # A marker objective is the most it may match: 1% against 0.5% is also 2x.
        marker_config = MonitorConfig(**{**config, "metric": "marker_rate", "objective": 0.005})
        assert round(burn_rate(Cohort(100, 1), marker_config), 4) == 2

    def test_multiwindow_burn_needs_both_windows(self) -> None:
        detector = self.slo()
        long = [{"count_unique(session.id)": 1000, "healthy_rate()": 0.90}]
        # The short window has recovered: the burn is over, nothing to report.
        short = [{"count_unique(session.id)": 100, "healthy_rate()": 1.0}]
        with patch(
            f"{MODULE}.Sessions.run_table_query",
            side_effect=rows({timedelta(hours=1): long, timedelta(minutes=5): short}),
        ):
            run_session_health_monitor(detector, NOW)
        assert self.sent() == []

        short = [{"count_unique(session.id)": 100, "healthy_rate()": 0.90}]
        with patch(
            f"{MODULE}.Sessions.run_table_query",
            side_effect=rows({timedelta(hours=1): long, timedelta(minutes=5): short}),
        ):
            packet = run_session_health_monitor(detector, NOW + timedelta(minutes=5))
        assert packet is not None
        assert packet.cohorts[None].burn_rate == 20
        (opened,) = self.sent()
        assert isinstance(opened, IssueOccurrence)
        assert opened.issue_title == "SLO: Checkout"
        assert opened.subtitle.startswith("Burning the error budget 20.0x")

    def test_budget_consumed_reads_the_slo_window(self) -> None:
        detector = self.slo(alert_on="budget_consumed", slo_window_days=28)
        whole = [{"count_unique(session.id)": 10_000, "healthy_rate()": 0.996}]
        with patch(
            f"{MODULE}.Sessions.run_table_query", side_effect=rows({timedelta(days=28): whole})
        ):
            packet = evaluate_monitor(detector, NOW)
        assert packet.cohorts[None].budget_consumed == 0.8

    def test_run_stores_the_status(self) -> None:
        detector = self.slo(alert_on="budget_consumed", slo_window_days=28)
        whole = [{"count_unique(session.id)": 10_000, "healthy_rate()": 0.996}]
        hour = [{"count_unique(session.id)": 100, "healthy_rate()": 0.99}]
        with patch(
            f"{MODULE}.Sessions.run_table_query",
            side_effect=rows({timedelta(days=28): whole, timedelta(hours=1): hour}),
        ) as query:
            run_session_health_monitor(detector, NOW)
        # The hour and 28 days the evaluation read are reused: only 6h and 3d are added.
        assert query.call_count == 4
        stored = SessionSloStatus.objects.get(detector=detector)
        assert stored.evaluated_at == NOW
        assert stored.error is None
        (cohort,) = stored.cohorts
        assert cohort["budgetConsumed"] == 0.8
        assert cohort["burnRates"] == {"1h": 2.0, "6h": None, "3d": None}

        # Refreshed at most every 15 minutes; an older run never overwrites a newer one.
        with patch(
            f"{MODULE}.Sessions.run_table_query",
            side_effect=rows({timedelta(days=28): whole}),
        ) as query:
            run_session_health_monitor(detector, NOW + timedelta(minutes=5))
            # The evaluation's own reads (the hour and the 28 days), not the status's.
            assert query.call_count == 2
            run_session_health_monitor(detector, NOW + timedelta(minutes=15))
        assert SessionSloStatus.objects.get(detector=detector).evaluated_at == NOW + timedelta(
            minutes=15
        )
        with patch(f"{MODULE}.slo_status_due", return_value=True):
            with patch(f"{MODULE}.Sessions.run_table_query", return_value={"data": []}):
                run_session_health_monitor(detector, NOW)
        assert SessionSloStatus.objects.get(detector=detector).evaluated_at == NOW + timedelta(
            minutes=15
        )

    def test_run_stores_the_error(self) -> None:
        detector = self.slo(metric="marker_rate", marker_id="999999", objective=0.01)
        assert run_session_health_monitor(detector, NOW) is None
        stored = SessionSloStatus.objects.get(detector=detector)
        assert stored.cohorts == []
        assert stored.error is not None and "999999" in stored.error


class ScheduleTest(MonitorTestCase):
    def test_runs_due_monitors_with_the_feature(self) -> None:
        detector = self.monitor(
            {"kind": "alert", "metric": "healthy_rate", "time_window": 3600}, THRESHOLD
        )
        disabled = self.monitor({"kind": "alert", "metric": "healthy_rate"}, THRESHOLD)
        disabled.update(enabled=False)
        with (
            patch("sentry.sessions_v2.tasks.run_session_health_monitor.delay") as delay,
            patch("sentry.sessions_v2.monitors.is_due", return_value=True),
        ):
            schedule_session_health_monitors()
            delay.assert_not_called()
            with self.feature(FEATURE):
                schedule_session_health_monitors()
        assert [call.kwargs["detector_id"] for call in delay.call_args_list] == [detector.id]

    def test_is_due_spreads_by_id(self) -> None:
        detector = self.monitor(
            {"kind": "alert", "metric": "healthy_rate", "time_window": 3600}, THRESHOLD
        )
        due = [is_due(detector, NOW + timedelta(minutes=5 * i)) for i in range(12)]
        # A one-hour window is read every 5 minutes.
        assert all(due)
        slo = self.monitor(
            {
                "kind": "slo",
                "metric": "healthy_rate",
                "objective": 0.99,
                "alert_on": "budget_consumed",
            },
            THRESHOLD,
        )
        assert sum(is_due(slo, NOW + timedelta(minutes=5 * i)) for i in range(12)) == 1


class SessionHealthDetectorApiTest(APITestCase):
    endpoint = "sentry-api-0-organization-project-detector-index"
    method = "POST"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.marker = HealthMarker.objects.create(
            organization=self.organization, name="Checkout failed", query=CHECKOUT
        )

    def payload(self, **config: Any) -> dict[str, Any]:
        return {
            "name": "Checkout failed on Safari",
            "type": "session_health",
            "config": {
                "kind": "alert",
                "metric": "marker_rate",
                "markerId": str(self.marker.id),
                "groupBy": "browser.name",
                **config,
            },
            "conditionGroup": {
                "logicType": "any",
                "conditions": [
                    {"type": "gt", "comparison": 0.05, "conditionResult": 75},
                    {"type": "lte", "comparison": 0.05, "conditionResult": 0},
                ],
            },
        }

    def test_create_needs_the_feature(self) -> None:
        self.get_error_response(
            self.organization.slug, self.project.slug, **self.payload(), status_code=400
        )

    def test_create(self) -> None:
        with self.feature(FEATURE):
            response = self.get_success_response(
                self.organization.slug, self.project.slug, **self.payload(), status_code=201
            )
        detector = Detector.objects.get(id=response.data["id"])
        assert detector.type == "session_health"
        assert detector.config["marker_id"] == str(self.marker.id)
        assert detector.config["group_by"] == "browser.name"
        assert response.data["config"]["markerId"] == str(self.marker.id)

    def test_rejects_a_marker_of_another_project(self) -> None:
        other = self.create_project(organization=self.organization)
        marker = HealthMarker.objects.create(
            organization=self.organization, project=other, name="Elsewhere", query=CHECKOUT
        )
        with self.feature(FEATURE):
            response = self.get_error_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(markerId=str(marker.id)),
                status_code=400,
            )
        assert "config" in response.data

    def test_rejects_a_bad_query_and_unknown_config(self) -> None:
        with self.feature(FEATURE):
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(query="has:"),
                status_code=400,
            )
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(surprise=True),
                status_code=400,
            )

    def test_slo_needs_an_objective(self) -> None:
        with self.feature(FEATURE):
            self.get_error_response(
                self.organization.slug,
                self.project.slug,
                **self.payload(kind="slo"),
                status_code=400,
            )


class SessionSlosEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def url(self) -> str:
        return reverse(
            "sentry-api-0-organization-session-slos",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def test_status(self) -> None:
        Detector.objects.create(
            project=self.project,
            type="session_health",
            name="Checkout 99.5%",
            config={"kind": "slo", "metric": "healthy_rate", "objective": 0.995},
        )
        Detector.objects.create(
            project=self.project,
            type="session_health",
            name="An alert, not an SLO",
            config={"kind": "alert", "metric": "healthy_rate"},
        )
        assert self.client.get(self.url()).status_code == 404

        whole = [{"count_unique(session.id)": 10_000, "healthy_rate()": 0.996}]
        hour = [{"count_unique(session.id)": 100, "healthy_rate()": 0.99}]
        # Not evaluated by the monitor task yet: evaluated once, here, and stored.
        with (
            self.feature(FEATURE),
            # The SLO page reads the sessions' last state (no cap on sessions), each window
            # read from a day earlier for the sessions still active in it.
            override_options({FALLBACK_OPTION: False}),
            patch(
                f"{MODULE}.Sessions.run_last_state_table_query",
                side_effect=rows(
                    {
                        timedelta(days=28) + ACTIVE_LOOKBACK: whole,
                        timedelta(hours=1) + ACTIVE_LOOKBACK: hour,
                    }
                ),
            ),
        ):
            response = self.client.get(self.url())
        assert response.status_code == 200
        (slo,) = response.data
        assert slo["monitor"]["name"] == "Checkout 99.5%"
        assert slo["error"] is None
        (cohort,) = slo["cohorts"]
        assert cohort["attainment"] == 0.996
        assert cohort["budgetConsumed"] == 0.8
        assert cohort["budgetRemaining"] == 0.2
        assert cohort["met"] is True
        assert cohort["burnRates"] == {"1h": 2.0, "6h": None, "3d": None}
        assert SessionSloStatus.objects.filter(detector__name="Checkout 99.5%").exists()

        # From then on the page reads what is stored, and queries nothing.
        with (
            self.feature(FEATURE),
            patch(f"{MODULE}.Sessions.run_last_state_table_query") as last_state,
            patch(f"{MODULE}.Sessions.run_table_query") as table,
        ):
            again = self.client.get(self.url())
        last_state.assert_not_called()
        table.assert_not_called()
        assert again.data[0]["cohorts"] == slo["cohorts"]
        assert again.data[0]["evaluatedAt"] is not None

    def test_stored_error(self) -> None:
        detector = Detector.objects.create(
            project=self.project,
            type="session_health",
            name="Gone",
            config={"kind": "slo", "metric": "marker_rate", "marker_id": "1", "objective": 0.01},
        )
        SessionSloStatus.objects.create(
            detector=detector, evaluated_at=NOW, cohorts=[], error="Health marker 1 is gone."
        )
        with self.feature(FEATURE):
            response = self.client.get(self.url())
        (slo,) = response.data
        assert slo["error"] == "Health marker 1 is gone."
        assert slo["cohorts"] == []


class LastStateCohortsTest(TestCase):
    """Monitors and SLOs read each session once, in its last state, with no cap on sessions: a
    28-day SLO over a busy project is one query, not more than 100,000 sessions grouped."""

    def test_reads_sessions_active_in_the_window(self) -> None:
        start = NOW - timedelta(days=28)
        config: MonitorConfig = {"kind": "slo", "metric": "healthy_rate", "group_by": "release"}
        data = {
            "release": "1.0",
            "count_unique(session.id)": 2_000_000,
            "healthy_rate()": 0.99,
        }
        with patch(f"{MODULE}.Sessions.run_last_state_table_query") as query:
            query.return_value = {"data": [data]}
            cohorts = fetch_cohorts(self.project, config, "healthy_rate()", start, NOW, "test")
        kwargs = query.call_args.kwargs
        # Sessions started up to a day before the window and still active in it count too.
        assert kwargs["params"].start == start - ACTIVE_LOOKBACK
        assert kwargs["state_query"] == f"session.last_seen:>={start.timestamp():.0f}"
        assert kwargs["selected_columns"] == [
            "release",
            "count_unique(session.id)",
            "healthy_rate()",
        ]
        assert cohorts["1.0"] == Cohort(2_000_000, 0.99 * 2_000_000)

    def test_group_by_an_added_rows_attribute_reads_the_rows(self) -> None:
        # `agent.model` is only on the agent summary row, never on the last state.
        config: MonitorConfig = {
            "kind": "alert",
            "metric": "healthy_rate",
            "group_by": "agent.model",
        }
        data = {"agent.model": "gpt-4o", "count_unique(session.id)": 50, "healthy_rate()": 0.9}
        with (
            override_options({FALLBACK_OPTION: False}),
            patch(f"{MODULE}.Sessions.run_table_query", return_value={"data": [data]}) as query,
            patch(f"{MODULE}.Sessions.run_last_state_table_query") as last_state,
        ):
            cohorts = fetch_cohorts(
                self.project, config, "healthy_rate()", NOW - timedelta(hours=1), NOW, "test"
            )
        last_state.assert_not_called()
        assert query.call_args.kwargs["selected_columns"][0] == "agent.model"
        assert cohorts["gpt-4o"] == Cohort(50, 0.9 * 50)

    def test_fallback_reads_the_rows(self) -> None:
        config: MonitorConfig = {"kind": "alert", "metric": "healthy_rate"}
        with (
            override_options({FALLBACK_OPTION: True}),
            patch(f"{MODULE}.Sessions.run_table_query", return_value={"data": []}) as query,
            patch(f"{MODULE}.Sessions.run_last_state_table_query") as last_state,
        ):
            fetch_cohorts(
                self.project, config, "healthy_rate()", NOW - timedelta(hours=1), NOW, "test"
            )
        last_state.assert_not_called()
        assert query.call_args.kwargs["params"].start == NOW - timedelta(hours=1)
