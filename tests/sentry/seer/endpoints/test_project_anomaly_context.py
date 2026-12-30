from datetime import timedelta

from django.test import override_settings

from sentry.models.group import GroupStatus
from sentry.testutils.cases import APITestCase, SnubaTestCase, SpanTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.types.group import GroupSubStatus
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

_SECRET = "anomaly-context-test-secret"
_ERRORS = {"dataset": "errors", "aggregate": "count()", "query": ""}
_REQUESTS = {"dataset": "spans", "aggregate": "count()", "query": "is_transaction:true"}


@with_feature("organizations:investigations")
@override_settings(SEER_API_SHARED_SECRET=_SECRET)
class ProjectAnomalyContextTest(APITestCase, SnubaTestCase, SpanTestCase):
    endpoint = "sentry-api-0-project-anomaly-context"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.start = before_now(minutes=15).replace(second=0, microsecond=0)
        self.window = {
            "started_at": self.start.isoformat(),
            "ended_at": (self.start + timedelta(minutes=2)).isoformat(),
            "environment": "production",
        }
        self.create_environment(project=self.project, name="production")
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization,
                scope_list=["org:read"],
                project_ids=[self.project.id],
            )
        self.client.credentials(
            HTTP_X_VIEWER_CONTEXT=encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=account.id),
                    organization_id=self.organization.id,
                ),
                key=_SECRET,
            )
        )

    def test_follow_up_filters_and_historical_end_keep_the_detector_scope(self) -> None:
        for user, env, offset in (
            ("first", "production", 0),
            ("second", "production", 1),
            ("second", "staging", 1),
            ("second", "production", 2),
        ):
            self.store_event(
                data={
                    "exception": [{"value": "Failure"}],
                    "environment": env,
                    "timestamp": (self.start + timedelta(minutes=offset)).isoformat(),
                    "user": {"id": user},
                },
                project_id=self.project.id,
            )

        response = self.get_success_response(
            self.organization.id,
            self.project.id,
            **self.window,
            firing={**_ERRORS, "query": "event.type:error !user.id:first"},
            compare_with=[_ERRORS],
            breakdowns=["user.id"],
        )

        filtered, all_errors = response.data["series"]
        assert filtered["incident_values"] == [0, 1]
        assert all_errors["incident_values"] == [1, 1]
        [users] = response.data["breakdowns"]
        assert [row["value"] for row in users["rows"]] == ["second"]
        assert {item["kind"] for item in response.data["nearby_changes"] if item["ok"]} == {
            "feature_flags"
        }

    def test_grouped_requests_keep_a_literal_row_and_compare_all_rows(self) -> None:
        endpoint = r"App\Handler"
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
                for transaction in (endpoint, "other")
            ]
        )
        response = self.get_success_response(
            self.organization.id,
            self.project.id,
            **self.window,
            firing={
                **_REQUESTS,
                "group_by": "transaction",
                "dimension_value": endpoint,
                "per": _REQUESTS,
            },
        )

        [row] = response.data["series"]
        assert row["incident_values"] == [0.5, None]
        [split] = response.data["breakdowns"]
        assert {r["value"]: r["incident_share"] for r in split["rows"]} == {
            endpoint: 0.5,
            "other": 0.5,
        }

    def test_measures_other_percentiles_than_the_detector(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {"is_segment": True, "sentry_tags": {"environment": "production"}},
                    start_ts=self.start,
                    duration=duration,
                )
                for duration in (100, 100, 100, 900)
            ]
        )
        p50, p100 = (
            {**_REQUESTS, "aggregate": f"{percentile}(span.duration)"}
            for percentile in ("p50", "p100")
        )

        response = self.get_success_response(
            self.organization.id, self.project.id, **self.window, firing=p50, compare_with=[p100]
        )

        assert [series["incident_values"] for series in response.data["series"]] == [
            [100, None],
            [900, None],
        ]
        assert [series["significance"]["samples"] for series in response.data["series"]] == [4, 4]

    def test_filters_on_aggregates_fail_only_their_own_series(self) -> None:
        response = self.get_success_response(
            self.organization.id,
            self.project.id,
            **self.window,
            firing={**_REQUESTS, "query": "is_transaction:true count():>100"},
            compare_with=[{**_ERRORS, "query": "count():>100"}, _REQUESTS],
        )

        assert [series["ok"] for series in response.data["series"]] == [False, False, True]

    def test_empty_value_selects_errors_without_the_field(self) -> None:
        for data in ({}, {"release": "v1", "user": {"id": "one"}}):
            self.store_event(
                data={
                    "message": "Failure",
                    "environment": "production",
                    "timestamp": self.start.isoformat(),
                    **data,
                },
                project_id=self.project.id,
            )

        response = self.get_success_response(
            self.organization.id,
            self.project.id,
            **self.window,
            firing={**_ERRORS, "group_by": "release", "dimension_value": ""},
            compare_with=[
                {**_ERRORS, "group_by": "user.id", "dimension_value": value}
                for value in ("", "one")
            ],
        )

        assert [series["incident_values"] for series in response.data["series"]] == [[1, 0]] * 3

    def test_issue_status_filter_selects_only_matching_errors(self) -> None:
        _, archived = [
            self.store_event(
                data={
                    "message": issue,
                    "fingerprint": [issue],
                    "environment": "production",
                    "timestamp": self.start.isoformat(),
                },
                project_id=self.project.id,
            ).group
            for issue in ("open", "archived")
        ]
        assert archived is not None
        archived.status = GroupStatus.IGNORED
        archived.substatus = GroupSubStatus.FOREVER
        archived.save(update_fields=["status", "substatus"])

        response = self.get_success_response(
            self.organization.id,
            self.project.id,
            **self.window,
            firing={**_ERRORS, "query": "is:unresolved"},
            compare_with=[_ERRORS],
        )

        unresolved, all_errors = response.data["series"]
        assert unresolved["incident_values"] == [1, 0]
        assert all_errors["incident_values"] == [2, 0]

    def test_service_account_cannot_read_another_project(self) -> None:
        other = self.create_project(organization=self.organization)
        self.get_error_response(
            self.organization.id, other.id, **self.window, firing=_ERRORS, status_code=403
        )

    def test_rejects_scope_expansion_and_unbounded_queries(self) -> None:
        invalid: list[dict[str, object]] = [
            {"all_environments": True},
            {"firing": [_ERRORS]},
            {"compare_with": [_ERRORS] * 4},
            {"firing": {**_ERRORS, "group_by": "release"}},
            {"firing": {**_ERRORS, "aggregate": "failure_rate()"}},
            {"ended_at": self.window["started_at"]},
        ]
        for overrides in invalid:
            self.get_error_response(
                self.organization.id,
                self.project.id,
                raw_data={**self.window, "firing": _ERRORS, **overrides},
                status_code=400,
            )
