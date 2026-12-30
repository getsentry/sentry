from datetime import timedelta

from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature


@with_feature("organizations:investigations")
class ProjectAnomalyContextTest(APITestCase, SnubaTestCase):
    endpoint = "sentry-api-0-project-anomaly-context"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.start = before_now(minutes=10).replace(second=0, microsecond=0)
        self.create_environment(project=self.project, name="production")
        self.firing = {
            "environment": "production",
            "signal": "errors",
            "metric": "count",
            "changeType": "spike",
            "startedAt": self.start.isoformat(),
        }

    def test_returns_the_input_an_investigation_starts_with(self) -> None:
        for offset in (0, 1):
            self.store_event(
                data={
                    "exception": [{"value": "Failure"}],
                    "environment": "production",
                    "timestamp": (self.start + timedelta(minutes=offset)).isoformat(),
                },
                project_id=self.project.id,
            )

        response = self.get_success_response(
            self.organization.slug, self.project.slug, **self.firing
        )

        assert response.data["projectIds"] == [self.project.id]
        evidence = response.data["evidence"]
        assert evidence["changeType"] == "spike"
        assert evidence["series"] == {"dataset": "errors", "aggregate": "count()", "query": ""}
        context = response.data["anomalyContext"]
        assert context["series"][0]["incidentValues"][:2] == [1, 1]
        assert "nearbyChanges" in context

    def test_fills_in_the_query_of_a_sliced_signal(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            **{**self.firing, "signal": "endpoints", "metric": "p95", "dimensionValue": "/pay"},
        )

        evidence = response.data["evidence"]
        assert evidence["dimensionValue"] == "/pay"
        assert evidence["series"]["groupBy"] == "transaction"

    def test_rejects_a_signal_the_detector_does_not_have(self) -> None:
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            **{**self.firing, "signal": "weather"},
            status_code=400,
        )
