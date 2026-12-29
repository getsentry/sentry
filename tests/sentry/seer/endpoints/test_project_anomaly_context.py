from datetime import timedelta

from django.test import override_settings

from sentry.testutils.cases import APITestCase, SnubaTestCase, SpanTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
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
            "startedAt": self.start.isoformat(),
            "endedAt": (self.start + timedelta(minutes=2)).isoformat(),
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
            series=[
                {**_ERRORS, "query": "event.type:error !user.id:first"},
                _ERRORS,
            ],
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
            series=[
                {
                    **_REQUESTS,
                    "group_by": "transaction",
                    "dimension_value": endpoint,
                    "per": _REQUESTS,
                }
            ],
        )

        [row] = response.data["series"]
        assert row["incident_values"] == [0.5, None]
        [split] = response.data["breakdowns"]
        assert {r["value"]: r["incident_share"] for r in split["rows"]} == {
            endpoint: 0.5,
            "other": 0.5,
        }

    def test_filters_on_aggregates_fail_only_their_own_series(self) -> None:
        response = self.get_success_response(
            self.organization.id,
            self.project.id,
            **self.window,
            series=[
                {**_REQUESTS, "query": "is_transaction:true count():>100"},
                {**_ERRORS, "query": "count():>100"},
                _REQUESTS,
            ],
        )

        assert [series["ok"] for series in response.data["series"]] == [False, False, True]

    def test_failures_per_request(self) -> None:
        self.store_spans(
            [
                self.create_span(
                    {
                        "is_segment": True,
                        "sentry_tags": {"environment": "production", "status": status},
                    },
                    start_ts=self.start + timedelta(minutes=offset),
                    duration=50,
                )
                for offset, status in ((0, "internal_error"), (0, "ok"), (1, "ok"))
            ]
        )

        response = self.get_success_response(
            self.organization.id,
            self.project.id,
            startedAt=self.window["startedAt"],
            endedAt=(self.start + timedelta(minutes=3)).isoformat(),
            environment="production",
            series=[{**_REQUESTS, "aggregate": "failure_count()", "per": _REQUESTS}],
        )

        [rate] = response.data["series"]
        # A minute without failures is 0. A minute without requests has no rate.
        assert rate["incident_values"] == [0.5, 0, None]

    def test_empty_release_selects_errors_without_a_release(self) -> None:
        for data in ({}, {"release": "v1"}):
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
            series=[{**_ERRORS, "group_by": "release", "dimension_value": ""}],
        )

        assert response.data["series"][0]["incident_values"] == [1, 0]

    def test_service_account_cannot_read_another_project(self) -> None:
        other = self.create_project(organization=self.organization)
        self.get_error_response(
            self.organization.id, other.id, **self.window, series=[_ERRORS], status_code=403
        )

    def test_rejects_scope_expansion_and_unbounded_queries(self) -> None:
        invalid: list[dict[str, object]] = [
            {"allEnvironments": True},
            {"series": []},
            {"series": [_ERRORS] * 5},
            {"series": [{**_ERRORS, "group_by": "release"}]},
            {"series": [{**_ERRORS, "aggregate": "failure_rate()"}]},
            {"series": [{**_ERRORS, "aggregate": "failure_count()"}]},
            {"endedAt": self.window["startedAt"]},
        ]
        for overrides in invalid:
            self.get_error_response(
                self.organization.id,
                self.project.id,
                raw_data={**self.window, "series": [_ERRORS], **overrides},
                status_code=400,
            )
