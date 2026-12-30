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
        self.evidence = {
            "signal": "errors",
            "changeType": "spike",
            "startedAt": self.start.isoformat(),
            "metric": "count",
            "series": {"dataset": "errors", "aggregate": "count()", "query": "event.type:error"},
        }

    def test_returns_the_context_an_investigation_starts_with(self) -> None:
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
            self.organization.slug,
            self.project.slug,
            environment="production",
            evidence=self.evidence,
        )

        context = response.data["anomalyContext"]
        firing = context["series"][0]
        assert firing["series"]["query"] == "event.type:error"
        assert firing["incidentValues"][:2] == [1, 1]
        assert "nearbyChanges" in context

    def test_rejects_evidence_the_detector_cannot_send(self) -> None:
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            environment="production",
            evidence={**self.evidence, "signal": "weather"},
            status_code=400,
        )
