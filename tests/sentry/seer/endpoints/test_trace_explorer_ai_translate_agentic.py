from unittest.mock import MagicMock, Mock, patch

import meteorjson as orjson
from django.test import override_settings
from rest_framework import status
from urllib3 import HTTPResponse

from sentry.models.apitoken import ApiToken
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode


@with_feature("organizations:seer-explorer")
@override_settings(SENTRY_SELF_HOSTED=False)
class SearchAgentTranslateEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.organization = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.organization)
        self.url = f"/api/0/organizations/{self.organization.slug}/search-agent/translate/"

        self.seer_access_patcher = patch(
            "sentry.seer.endpoints.trace_explorer_ai_translate_agentic.has_seer_access_with_detail",
            return_value=(True, None),
        )
        self.seer_access_patcher.start()

    def tearDown(self) -> None:
        self.seer_access_patcher.stop()
        super().tearDown()

    @patch(
        "sentry.seer.endpoints.trace_explorer_ai_translate_agentic.send_translate_agentic_request"
    )
    @patch("django.conf.settings.SEER_AUTOFIX_URL", "https://seer.example.com")
    def test_translate_successful(self, mock_send_request: MagicMock) -> None:
        mock_send_request.return_value = {"query": "transaction.duration:>1000", "status": "ok"}

        response = self.client.post(
            self.url,
            data={
                "project_ids": [self.project.id],
                "natural_language_query": "Find slow transactions",
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"query": "transaction.duration:>1000", "status": "ok"}

        mock_send_request.assert_called_once_with(
            self.organization.id,
            self.organization.slug,
            [self.project.id],
            "Find slow transactions",
            strategy="Traces",
            user_email=self.user.email,
            timezone=None,
            model_name=None,
            metric_context=None,
            viewer_context={
                "organization_id": self.organization.id,
                "user_id": self.user.id,
            },
            options={
                "cross_event": False,
                "reflection_step": False,
                "code_mode": False,
                "source": "frontend",
            },
        )

    @patch(
        "sentry.seer.endpoints.trace_explorer_ai_translate_agentic.send_translate_agentic_request"
    )
    @patch("django.conf.settings.SEER_AUTOFIX_URL", "https://seer.example.com")
    def test_translate_forwards_mcp_source(self, mock_send_request: MagicMock) -> None:
        mock_send_request.return_value = {"query": "", "status": "ok"}
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["org:read"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

        response = self.client.post(
            self.url,
            data={
                "project_ids": [self.project.id],
                "natural_language_query": "Find slow transactions",
                "referrer": "search_bar",
            },
            format="json",
            HTTP_USER_AGENT="sentry-mcp/1.2.3 (https://mcp.sentry.dev)",
        )

        assert response.status_code == status.HTTP_200_OK
        assert mock_send_request.call_args.kwargs["options"]["source"] == "mcp"

    @patch(
        "sentry.seer.endpoints.trace_explorer_ai_translate_agentic.send_translate_agentic_request"
    )
    @patch("django.conf.settings.SEER_AUTOFIX_URL", "https://seer.example.com")
    def test_translate_forwards_metric_context(self, mock_send_request: MagicMock) -> None:
        """Metrics tab scopes the agent to a specific metric via options.metric_context.
        The sync translate path must forward it like the async /start/ path does."""
        mock_send_request.return_value = {"query": "metric.name:foo", "status": "ok"}

        metric_context = {
            "metric_name": "http.request.duration",
            "metric_type": "distribution",
            "metric_unit": "millisecond",
        }

        response = self.client.post(
            self.url,
            data={
                "project_ids": [self.project.id],
                "natural_language_query": "p95 of request duration",
                "strategy": "Metrics",
                "options": {"metric_context": metric_context},
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        _, kwargs = mock_send_request.call_args
        assert kwargs["strategy"] == "Metrics"
        assert kwargs["metric_context"] == metric_context

    @override_settings(SEER_AUTOFIX_URL="https://seer.example.com")
    @with_feature(
        [
            "organizations:seer-assisted-query-codemode",
            "organizations:explore-interpolation-and-smoothing",
            "organizations:tracemetrics-enabled",
        ]
    )
    @patch(
        "sentry.seer.endpoints.trace_explorer_ai_translate_agentic.make_translate_agentic_request"
    )
    def test_translate_returns_transformed_code_mode_suggestion(self, seer_request: Mock) -> None:
        suggestion = {
            "query": "metric.name:request.duration metric.type:distribution",
            "group_by": [],
            "sort": "",
            "stats_period": "24h",
            "mode": "aggregates",
            "visualization": [
                {
                    "chart_type": 0,
                    "y_axes": ["p95(value,request.duration,distribution,none)"],
                    "interval": "1h",
                    "transformations": ["fill(linear)", "smooth(ema,5,0.25)"],
                },
            ],
        }
        final_response = {"responses": [suggestion], "unsupported_reason": None}
        seer_request.return_value = HTTPResponse(body=orjson.dumps(final_response), status=200)

        response = self.client.post(
            self.url,
            data={
                "project_ids": [self.project.id],
                "natural_language_query": "Show smoothed p95 request duration",
                "strategy": "Metrics",
                "options": {"code_mode": True},
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == final_response
        assert seer_request.call_args.args[0]["options"]["code_mode"] is True

    def test_translate_missing_parameters(self) -> None:
        response = self.client.post(
            self.url,
            data={
                "project_ids": [],
                "natural_language_query": "",
            },
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "project_ids" in response.data
        assert "natural_language_query" in response.data
