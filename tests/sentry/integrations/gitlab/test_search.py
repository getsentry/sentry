from typing import cast
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs

import meteorjson as orjson
import responses
from django.urls import reverse
from requests import PreparedRequest

from fixtures.gitlab import GitLabTestCase
from sentry.integrations.gitlab.client import GitLabApiClient
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.types import EventLifecycleOutcome, IntegrationProviderSlug
from sentry.shared_integrations.constants import ERR_HTML_RESPONSE, ERR_UNAUTHORIZED
from sentry.testutils.asserts import assert_middleware_metrics
from sentry.testutils.silo import control_silo_test


@control_silo_test
class GitlabSearchTest(GitLabTestCase):
    provider = IntegrationProviderSlug.GITLAB.value

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse(
            "sentry-extensions-gitlab-search",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "integration_id": self.installation.model.id,
            },
        )

    # Happy Paths
    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_finds_external_issue_results(self, mock_record: MagicMock) -> None:
        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/projects/5/issues?scope=all&search=AEIOU",
            json=[
                {"iid": 25, "title": "AEIOU Error", "project_id": "5"},
                {"iid": 45, "title": "AEIOU Error", "project_id": "5"},
            ],
        )
        resp = self.client.get(
            self.url, data={"field": "externalIssue", "query": "AEIOU", "project": "5"}
        )

        assert resp.status_code == 200
        assert resp.data == [
            {"value": "5#25", "label": "(#25) AEIOU Error"},
            {"value": "5#45", "label": "(#45) AEIOU Error"},
        ]
        assert len(mock_record.mock_calls) == 6
        middleware_calls = mock_record.mock_calls[:3] + mock_record.mock_calls[-1:]
        assert_middleware_metrics(middleware_calls)
        start, success = mock_record.mock_calls[3:-1]
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert success.args[0] == EventLifecycleOutcome.SUCCESS

    @responses.activate
    def test_finds_external_issue_results_with_iid(self) -> None:
        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/projects/5/issues?scope=all&iids=25",
            json=[{"iid": 25, "title": "AEIOU Error", "project_id": "5"}],
        )
        resp = self.client.get(
            self.url, data={"field": "externalIssue", "query": "25", "project": "5"}
        )

        assert resp.status_code == 200
        assert resp.data == [{"value": "5#25", "label": "(#25) AEIOU Error"}]

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_finds_project_results(self, mock_record: MagicMock) -> None:
        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/groups/1/projects?search=GetSentry&simple=True&include_subgroups=False&page=1&per_page=100&order_by=last_activity_at",
            json=[
                {
                    "id": "1",
                    "name_with_namespace": "GetSentry / Sentry",
                    "path_with_namespace": "getsentry/sentry",
                    "web_url": "https://example.gitlab.com/getsentry/sentry",
                },
                {
                    "id": "2",
                    "name_with_namespace": "GetSentry2 / Sentry2",
                    "path_with_namespace": "getsentry2/sentry2",
                    "web_url": "https://example.gitlab.com/getsentry2/sentry2",
                },
            ],
        )
        resp = self.client.get(self.url, data={"field": "project", "query": "GetSentry"})

        assert resp.status_code == 200
        assert resp.data == [
            {"value": "1", "label": "GetSentry / Sentry"},
            {"value": "2", "label": "GetSentry2 / Sentry2"},
        ]
        assert len(mock_record.mock_calls) == 6
        middleware_calls = mock_record.mock_calls[:3] + mock_record.mock_calls[-1:]
        assert_middleware_metrics(middleware_calls)
        start, success = mock_record.mock_calls[3:-1]
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert success.args[0] == EventLifecycleOutcome.SUCCESS

    @responses.activate
    def test_finds_project_results_with_pagination(self) -> None:
        project_a = {
            "id": "1",
            "name_with_namespace": "GetSentry / Sentry",
            "path_with_namespace": "getsentry/sentry",
            "web_url": "https://example.gitlab.com/getsentry/sentry",
        }
        project_b = {
            "id": "2",
            "name_with_namespace": "GetSentry2 / Sentry2",
            "path_with_namespace": "getsentry2/sentry2",
            "web_url": "https://example.gitlab.com/getsentry2/sentry2",
        }

        def request_callback(request: PreparedRequest) -> tuple[int, dict[str, str], str]:
            query = parse_qs(cast(str, request.url).split("?")[1])
            # allow for 220 responses
            if int(query["page"][0]) >= 3:
                projects = [project_a, project_b] * 10
            else:
                projects = [project_a, project_b] * 50
            return 200, {}, orjson.dumps(projects).decode()

        responses.add_callback(
            responses.GET,
            "https://example.gitlab.com/api/v4/groups/1/projects",
            callback=request_callback,
        )
        resp = self.client.get(self.url, data={"field": "project", "query": "GetSentry"})

        assert resp.status_code == 200
        assert resp.data[0] == {"value": "1", "label": "GetSentry / Sentry"}
        assert resp.data[1] == {"value": "2", "label": "GetSentry2 / Sentry2"}

        assert len(resp.data) == 220

    @responses.activate
    def test_prefetches_one_page_of_projects(self) -> None:
        projects = responses.get(
            "https://example.gitlab.com/api/v4/groups/1/projects",
            json=[
                {
                    "id": i,
                    "name_with_namespace": f"GetSentry / Project {i}",
                    "path_with_namespace": f"getsentry/project-{i}",
                    "web_url": f"https://example.gitlab.com/getsentry/project-{i}",
                }
                for i in range(GitLabApiClient.page_size)
            ],
        )
        resp = self.client.get(self.url, data={"field": "project", "query": ""})

        assert resp.status_code == 200
        assert resp.data[0] == {"value": "0", "label": "GetSentry / Project 0"}
        assert len(resp.data) == GitLabApiClient.page_size
        assert projects.call_count == 1

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_projects_request_halts_on_broken_integration(self, mock_record: MagicMock) -> None:
        # GitLab answers 401 to a revoked token, then refuses to refresh it.
        responses.post(
            "https://example.gitlab.com/oauth/token", status=400, json={"error": "invalid_grant"}
        )
        for status in (401, 403, 404, 429, 503):
            mock_record.reset_mock()
            responses.upsert(
                responses.GET,
                "https://example.gitlab.com/api/v4/groups/1/projects",
                status=status,
            )
            resp = self.client.get(self.url, data={"field": "project", "query": ""})

            assert resp.status_code == 400, status
            assert "detail" in resp.data, status
            outcomes = [call.args[0] for call in mock_record.mock_calls]
            assert EventLifecycleOutcome.HALTED in outcomes, status
            assert EventLifecycleOutcome.FAILURE not in outcomes, status

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_projects_request_error_hides_provider_response(self, mock_record: MagicMock) -> None:
        responses.get(
            "https://example.gitlab.com/api/v4/groups/1/projects",
            body="<html>internal-host.example.com</html>",
            status=500,
        )
        resp = self.client.get(self.url, data={"field": "project", "query": ""})

        assert resp.status_code == 400
        assert resp.data == {"detail": "Error Communicating with GitLab (HTTP 500): unknown error"}
        assert EventLifecycleOutcome.FAILURE in [call.args[0] for call in mock_record.mock_calls]

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_projects_request_halts_on_html_response(self, mock_record: MagicMock) -> None:
        responses.get(
            "https://example.gitlab.com/api/v4/groups/1/projects",
            body="<!DOCTYPE html><html><head><title>Sign in</title></head></html>",
            content_type="text/html",
        )
        resp = self.client.get(self.url, data={"field": "project", "query": ""})

        assert resp.status_code == 400
        assert resp.data == {"detail": ERR_HTML_RESPONSE.format(provider="GitLab")}
        outcomes = [call.args[0] for call in mock_record.mock_calls]
        assert EventLifecycleOutcome.HALTED in outcomes
        assert EventLifecycleOutcome.FAILURE not in outcomes

    @responses.activate
    def test_external_issue_without_selected_project(self) -> None:
        resp = self.client.get(
            self.url, data={"field": "externalIssue", "query": "AEIOU", "project": ""}
        )

        assert resp.status_code == 200
        assert resp.data == []
        assert len(responses.calls) == 0

    @responses.activate
    def test_finds_no_external_issues_results(self) -> None:
        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/projects/5/issues?scope=all&search=XYZ",
            json=[],
        )
        resp = self.client.get(
            self.url, data={"field": "externalIssue", "query": "XYZ", "project": "5"}
        )

        assert resp.status_code == 200
        assert resp.data == []

    @responses.activate
    def test_finds_no_external_issues_results_iid(self) -> None:
        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/projects/5/issues?scope=all&iids=11",
            json=[],
        )
        resp = self.client.get(
            self.url, data={"field": "externalIssue", "query": "11", "project": "5"}
        )

        assert resp.status_code == 200
        assert resp.data == []

    @responses.activate
    def test_finds_no_project_results(self) -> None:
        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/groups/1/projects?search=GetSentry&simple=True&include_subgroups=False&page=1&per_page=100&order_by=last_activity_at",
            json=[],
        )
        resp = self.client.get(self.url, data={"field": "project", "query": "GetSentry"})

        assert resp.status_code == 200
        assert resp.data == []

    # Request Validations
    def test_missing_field(self) -> None:
        resp = self.client.get(self.url, data={"query": "XYZ"})
        assert resp.status_code == 400

    def test_missing_query(self) -> None:
        resp = self.client.get(self.url, data={"query": "GetSentry"})

        assert resp.status_code == 400

    def test_invalid_field(self) -> None:
        resp = self.client.get(self.url, data={"field": "bad-field", "query": "GetSentry"})

        assert resp.status_code == 400

    @responses.activate
    def test_missing_project_with_external_issue_field(self) -> None:
        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/projects/5/issues?scope=all&search=AEIOU",
            json=[
                {"iid": 25, "title": "AEIOU Error", "project_id": "5"},
                {"iid": 45, "title": "AEIOU Error", "project_id": "5"},
            ],
        )
        resp = self.client.get(self.url, data={"field": "externalIssue", "query": "AEIOU"})

        assert resp.status_code == 400

    # Missing Resources
    def test_missing_integration(self) -> None:
        url = reverse(
            "sentry-extensions-gitlab-search",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "integration_id": "1234567890",
            },
        )
        resp = self.client.get(url, data={"field": "project", "query": "GetSentry"})

        assert resp.status_code == 404

    def test_missing_installation(self) -> None:
        # remove organization integration aka "uninstalling" installation
        assert self.installation.org_integration is not None
        org_integration = OrganizationIntegration.objects.get(
            id=self.installation.org_integration.id
        )
        org_integration.delete()
        resp = self.client.get(self.url, data={"field": "project", "query": "GetSentry"})

        assert resp.status_code == 404

    # Distributed System Issues
    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_search_issues_request_fails(self, mock_record: MagicMock) -> None:
        responses.get(
            "https://example.gitlab.com/api/v4/projects/5/issues",
            body="<html>internal-host.example.com</html>",
            status=500,
        )
        resp = self.client.get(
            self.url, data={"field": "externalIssue", "query": "GetSentry", "project": "5"}
        )
        assert resp.status_code == 400
        assert resp.data == {"detail": "Error Communicating with GitLab (HTTP 500): unknown error"}
        assert len(mock_record.mock_calls) == 6
        middleware_calls = mock_record.mock_calls[:3] + mock_record.mock_calls[-1:]
        assert_middleware_metrics(middleware_calls)
        start, failure = mock_record.mock_calls[3:-1]
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert failure.args[0] == EventLifecycleOutcome.FAILURE

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_search_issues_halts_on_broken_integration(self, mock_record: MagicMock) -> None:
        # GitLab answers 401 to a revoked token, then refuses to refresh it.
        responses.post(
            "https://example.gitlab.com/oauth/token", status=400, json={"error": "invalid_grant"}
        )
        for status, detail in (
            (200, ERR_HTML_RESPONSE.format(provider="GitLab")),
            (401, ERR_UNAUTHORIZED),
        ):
            mock_record.reset_mock()
            responses.upsert(
                responses.GET,
                "https://example.gitlab.com/api/v4/projects/5/issues",
                body="<!DOCTYPE html><html><head><title>Sign in</title></head></html>",
                content_type="text/html",
                status=status,
            )
            resp = self.client.get(
                self.url, data={"field": "externalIssue", "query": "GetSentry", "project": "5"}
            )

            assert resp.status_code == 400, status
            assert resp.data == {"detail": detail}
            outcomes = [call.args[0] for call in mock_record.mock_calls]
            assert EventLifecycleOutcome.HALTED in outcomes, status
            assert EventLifecycleOutcome.FAILURE not in outcomes, status

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_projects_request_fails(self, mock_record: MagicMock) -> None:
        responses.get("https://example.gitlab.com/api/v4/groups/1/projects", status=500)
        resp = self.client.get(self.url, data={"field": "project", "query": "GetSentry"})
        assert resp.status_code == 400
        assert len(mock_record.mock_calls) == 6
        middleware_calls = mock_record.mock_calls[:3] + mock_record.mock_calls[-1:]
        assert_middleware_metrics(middleware_calls)
        start, failure = mock_record.mock_calls[3:-1]
        assert start.args[0] == EventLifecycleOutcome.STARTED
        assert failure.args[0] == EventLifecycleOutcome.FAILURE
