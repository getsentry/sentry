import hashlib
import hmac
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import meteorjson as orjson
import responses
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory

from fixtures.github_enterprise import (
    ISSUES_ASSIGNED_EVENT_EXAMPLE,
    ISSUES_CLOSED_EVENT_EXAMPLE,
    ISSUES_REOPENED_EVENT_EXAMPLE,
    ISSUES_UNASSIGNED_EVENT_EXAMPLE,
    PULL_REQUEST_CLOSED_EVENT_EXAMPLE,
    PULL_REQUEST_EDITED_EVENT_EXAMPLE,
    PULL_REQUEST_OPENED_EVENT_EXAMPLE,
    PUSH_EVENT_EXAMPLE_INSTALLATION,
)
from sentry.integrations.github_enterprise.webhook import (
    GitHubEnterpriseCheckRunEventWebhook,
    GitHubEnterpriseCheckSuiteWebhook,
    GitHubEnterpriseGitHubComWebhookEndpoint,
    GitHubEnterpriseInstallationRepositoriesEventWebhook,
    GitHubEnterpriseIssueCommentEventWebhook,
    GitHubEnterprisePullRequestReviewCommentEventWebhook,
    GitHubEnterprisePullRequestReviewEventWebhook,
    GitHubEnterprisePullRequestReviewThreadEventWebhook,
    GitHubEnterpriseWebhookEndpoint,
    get_host,
)
from sentry.integrations.services.integration import integration_service
from sentry.issues.action_log import SYSTEM_ACTOR, ActionSource
from sentry.issues.action_log.types import PullRequestMergedAction
from sentry.middleware.integrations.parsers.github_enterprise import (
    GithubEnterpriseRequestParser,
)
from sentry.models.commit import Commit
from sentry.models.commitauthor import CommitAuthor
from sentry.models.pullrequest import PullRequest
from sentry.models.repository import Repository
from sentry.testutils.asserts import assert_failure_metric, assert_success_metric
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers import override_options
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.silo import control_silo_test


class WebhookTest(APITestCase):
    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/"
        self.metadata = {
            "url": "35.232.149.196",
            "id": "2",
            "name": "test-app",
            "webhook_secret": "b3002c3e321d4b7880360d397db2ccfd",
            "private_key": "private_key",
            "verify_ssl": True,
        }

    def test_get(self) -> None:
        response = self.client.get(self.url)
        assert response.status_code == 405

    def test_unknown_host_event(self) -> None:
        # No integration defined in the database, so event should be rejected
        # because we can't find metadata and secret for it
        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="99.99.99.99",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400

    def test_unregistered_event(self) -> None:
        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="UnregisteredEvent",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=56a3df597e02adbc17fb617502c70e19d96a6136",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 204

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_missing_payload(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=33521abeaaf9a57c2abf486e0ccd54d23cf36fec",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400
        assert b"Webhook payload not found" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_missing_github_event_header(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=33521abeaaf9a57c2abf486e0ccd54d23cf36fec",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400
        assert b"Missing X-GitHub-Event header" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_invalid_json(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=b'{"some_key": "value"',  # missing closing bracket
            content_type="application/json",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=33521abeaaf9a57c2abf486e0ccd54d23cf36fec",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_invalid_signature_event(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=33521abeaaf9a57c2abf486e0ccd54d23cf36fec",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 401
        assert b"Provided signature does not match the computed body signature" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_malformed_signature_too_short_sha1(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=33521a2abfcf36fec",  # hash is too short
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400
        assert b"Signature value does not match the expected format" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_malformed_signature_no_value_sha1(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400
        assert b"Signature value does not match the expected format" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_malformed_signature_too_short_sha256(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE_256="sha256=33521a2abfcf36fec",  # hash is too short
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400
        assert b"Signature value does not match the expected format" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_malformed_signature_no_value_sha256(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE_256="sha256=",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400
        assert b"Signature value does not match the expected format" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_sha256_signature_ok(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE_256="sha256=7fb2fed663d2f386f29c1cff8980e11738a435b7e3c9332c1ab1fcc870f8964b",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 204

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_sha256_signature_invalid(self, mock_installation: MagicMock) -> None:
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE_256="sha256=7fb2fed663d2f386f29c1cff8980e11738a435b7e3c9332c1ab1fcc870f8abcd",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 401
        assert b"Provided signature does not match the computed body signature" in response.content

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    @override_options({"github-enterprise-app.allowed-hosts-legacy-webhooks": ["35.232.149.196"]})
    def test_missing_signature_ok(self, mock_installation: MagicMock) -> None:
        # Old Github:e doesn't send a signature, so we have to accept that, but only for specific hosts.
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 204

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_missing_signature_fail_without_option_set(self, mock_installation: MagicMock) -> None:
        # Old Github:e doesn't send a signature, so we have to accept that, but only for specific hosts.
        mock_installation.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 400
        assert b"Missing headers X-Hub-Signature-256 or X-Hub-Signature" in response.content


@patch("sentry.integrations.github_enterprise.client.get_jwt")
@patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
class InstallationRepositoriesEventWebhookTest(APITestCase):
    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/"
        self.metadata = {
            "url": "35.232.149.196",
            "id": "2",
            "name": "test-app",
            "webhook_secret": "b3002c3e321d4b7880360d397db2ccfd",
            "private_key": "private_key",
            "verify_ssl": True,
        }

    @patch(
        "sentry.integrations.github.tasks.sync_repos_on_install_change.sync_repos_on_install_change.apply_async"
    )
    def test_handler_dispatches_task_with_ghe_provider(
        self,
        mock_apply_async: MagicMock,
        mock_get_installation_metadata: MagicMock,
        mock_get_jwt: MagicMock,
    ) -> None:
        """Verify the GHE handler looks up integrations with the correct provider."""
        mock_get_jwt.return_value = ""
        mock_get_installation_metadata.return_value = self.metadata

        integration = self.create_integration(
            external_id="35.232.149.196:12345",
            organization=self.project.organization,
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/testorg",
                "installation_id": "12345",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

        handler = GitHubEnterpriseInstallationRepositoriesEventWebhook()
        handler(
            event={
                "installation": {"id": 12345},
                "action": "added",
                "repositories_added": [{"id": 1, "full_name": "testorg/repo", "private": False}],
                "repositories_removed": [],
                "repository_selection": "selected",
                "sender": {"id": 1, "login": "testuser"},
            },
            host="35.232.149.196",
        )

        mock_apply_async.assert_called_once()
        kwargs = mock_apply_async.call_args[1]["kwargs"]
        assert kwargs["integration_id"] == integration.id


@patch("sentry.integrations.github_enterprise.client.get_jwt")
@patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
class PushEventWebhookTest(APITestCase):
    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/"
        self.metadata = {
            "url": "35.232.149.196",
            "id": "2",
            "name": "test-app",
            "webhook_secret": "b3002c3e321d4b7880360d397db2ccfd",
            "private_key": "private_key",
            "verify_ssl": True,
        }
        Repository.objects.create(
            organization_id=self.project.organization.id,
            external_id="35129377",
            provider="integrations:github_enterprise",
            name="baxterthehacker/public-repo",
        )

    @responses.activate
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_simple(
        self,
        mock_record: MagicMock,
        mock_get_installation_metadata: MagicMock,
        mock_get_jwt: MagicMock,
    ) -> None:
        responses.add(
            responses.POST,
            "https://35.232.149.196/extensions/github-enterprise/webhook/",
            status=204,
        )

        mock_get_jwt.return_value = ""
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration(
            external_id="35.232.149.196:12345",
            organization=self.project.organization,
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/baxterthehacker",
                "installation_id": "12345",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=2a0586cc46490b17441834e1e143ec3d8c1fe032",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        commit_list = list(
            Commit.objects.filter(
                # organization_id=project.organization_id,
            )
            .select_related("author")
            .order_by("-date_added")
        )

        assert len(commit_list) == 2

        commit = commit_list[0]

        assert commit.key == "133d60480286590a610a0eb7352ff6e02b9674c4"
        assert commit.message == "Update README.md (àgain)"
        assert commit.author is not None
        assert commit.author.name == "bàxterthehacker"
        assert commit.author.email == "baxterthehacker@users.noreply.github.com"
        assert commit.author.external_id is None
        assert commit.date_added == datetime(2015, 5, 5, 23, 45, 15, tzinfo=timezone.utc)

        commit = commit_list[1]

        assert commit.key == "0d1a26e67d8f5eaf1f6ba5c57fc3c7d91ac0fd1c"
        assert commit.message == "Update README.md"
        assert commit.author is not None
        assert commit.author.name == "bàxterthehacker"
        assert commit.author.email == "baxterthehacker@users.noreply.github.com"
        assert commit.author.external_id is None
        assert commit.date_added == datetime(2015, 5, 5, 23, 40, 15, tzinfo=timezone.utc)

        assert_success_metric(mock_record)

    @responses.activate
    @patch("sentry.integrations.github.webhook.PushEventWebhook.__call__")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_webhook_error_metric(
        self,
        mock_record: MagicMock,
        mock_event: MagicMock,
        mock_get_installation_metadata: MagicMock,
        mock_get_jwt: MagicMock,
    ) -> None:
        responses.add(
            responses.POST,
            "https://35.232.149.196/extensions/github-enterprise/webhook/",
            status=204,
        )

        mock_get_jwt.return_value = ""
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration(
            external_id="35.232.149.196:12345",
            organization=self.project.organization,
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/baxterthehacker",
                "installation_id": "12345",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

        error = Exception("error")
        mock_event.side_effect = error

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=2a0586cc46490b17441834e1e143ec3d8c1fe032",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 500

        assert_failure_metric(mock_record, error)

    def test_anonymous_lookup(
        self, mock_get_installation_metadata: MagicMock, mock_get_jwt: MagicMock
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration(
            external_id="35.232.149.196:12345",
            organization=self.project.organization,
            provider="github_enterprise",
            name="octocat",
            metadata={
                "domain_name": "35.232.149.196/baxterthehacker",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

        CommitAuthor.objects.create(
            external_id="github_enterprise:baxterthehacker",
            organization_id=self.project.organization_id,
            email="baxterthehacker@example.com",
            name="bàxterthehacker",
        )

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=2a0586cc46490b17441834e1e143ec3d8c1fe032",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        commit_list = list(
            Commit.objects.filter(organization_id=self.project.organization_id)
            .select_related("author")
            .order_by("-date_added")
        )

        # should be skipping the #skipsentry commit
        assert len(commit_list) == 2

        commit = commit_list[0]

        assert commit.key == "133d60480286590a610a0eb7352ff6e02b9674c4"
        assert commit.message == "Update README.md (àgain)"
        assert commit.author is not None
        assert commit.author.name == "bàxterthehacker"
        assert commit.author.email == "baxterthehacker@example.com"
        assert commit.date_added == datetime(2015, 5, 5, 23, 45, 15, tzinfo=timezone.utc)

        commit = commit_list[1]

        assert commit.key == "0d1a26e67d8f5eaf1f6ba5c57fc3c7d91ac0fd1c"
        assert commit.message == "Update README.md"
        assert commit.author is not None
        assert commit.author.name == "bàxterthehacker"
        assert commit.author.email == "baxterthehacker@example.com"
        assert commit.date_added == datetime(2015, 5, 5, 23, 40, 15, tzinfo=timezone.utc)

    @patch(
        "sentry.integrations.github_enterprise.integration.GitHubEnterpriseIntegration.get_client"
    )
    def test_does_not_build_client_for_locally_resolved_anonymous_author(
        self,
        mock_get_client: MagicMock,
        mock_get_installation_metadata: MagicMock,
        mock_get_jwt: MagicMock,
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration(
            external_id="35.232.149.196:12345",
            organization=self.project.organization,
            provider="github_enterprise",
            name="octocat",
            metadata={
                "domain_name": "35.232.149.196/baxterthehacker",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )
        author = self.create_commit_author(
            organization_id=self.project.organization_id, email="baxterthehacker@example.com"
        )
        author.update(external_id="github_enterprise:baxterthehacker")

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=2a0586cc46490b17441834e1e143ec3d8c1fe032",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204
        assert Commit.objects.filter(organization_id=self.project.organization_id).count() == 2
        mock_get_client.assert_not_called()

    @responses.activate
    def test_multiple_orgs(
        self, mock_get_installation_metadata: MagicMock, mock_get_jwt: MagicMock
    ) -> None:
        responses.add(
            responses.POST,
            "https://35.232.149.196/extensions/github-enterprise/webhook/",
            status=204,
        )

        mock_get_jwt.return_value = ""
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration(
            external_id="35.232.149.196:12345",
            organization=self.project.organization,
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/baxterthehacker",
                "installation_id": "12345",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

        org2 = self.create_organization()
        project2 = self.create_project(organization=org2, name="bar")

        Repository.objects.create(
            organization_id=project2.organization.id,
            external_id="77",
            provider="integrations:github_enterprise",
            name="another/repo",
        )

        self.create_integration(
            external_id="35.232.149.196:99",
            organization=org2,
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/another",
                "installation": {
                    "installation_id": "99",
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=2a0586cc46490b17441834e1e143ec3d8c1fe032",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        commit_list = list(
            Commit.objects.filter(organization_id=self.project.organization_id)
            .select_related("author")
            .order_by("-date_added")
        )

        assert len(commit_list) == 2

        commit_list = list(
            Commit.objects.filter(organization_id=org2.id)
            .select_related("author")
            .order_by("-date_added")
        )
        assert len(commit_list) == 0


@patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
class PullRequestEventWebhook(APITestCase):
    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/"
        self.webhook_secret = "b3002c3e321d4b7880360d397db2ccfd"
        self.metadata = {
            "url": "35.232.149.196",
            "id": "2",
            "name": "test-app",
            "webhook_secret": self.webhook_secret,
            "private_key": "private_key",
            "verify_ssl": True,
        }
        self.create_integration(
            external_id="35.232.149.196:234",
            organization=self.project.organization,
            provider="github_enterprise",
            name="octocat",
            metadata={
                "domain_name": "35.232.149.196/baxterthehacker",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )
        self.repo = Repository.objects.create(
            organization_id=self.project.organization.id,
            external_id="35129377",
            provider="integrations:github_enterprise",
            name="baxterthehacker/public-repo",
        )

    def _post_pull_request_event(self, body: bytes) -> None:
        signature = hmac.new(self.webhook_secret.encode(), body, hashlib.sha1).hexdigest()
        response = self.client.post(
            path=self.url,
            data=body,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="pull_request",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE=f"sha1={signature}",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 204

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_opened(
        self, mock_record: MagicMock, mock_get_installation_metadata: MagicMock
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PULL_REQUEST_OPENED_EVENT_EXAMPLE,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="pull_request",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=0b16e932708e7bbf258794307969f2c68d09b32b",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        prs = PullRequest.objects.filter(
            repository_id=self.repo.id, organization_id=self.project.organization.id
        )

        assert len(prs) == 1

        pr = prs[0]

        assert pr.key == "1"
        assert pr.external_id == "34778301"
        assert pr.message == "This is a pretty simple change that we need to pull into master."
        assert pr.title == "Update the README with new information"
        assert pr.author is not None
        assert pr.author.name == "baxterthehacker"

        assert_success_metric(mock_record)

    @patch("sentry.integrations.github.webhook.PullRequestEventWebhook.__call__")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_webhook_error_metric(
        self,
        mock_record: MagicMock,
        mock_event: MagicMock,
        mock_get_installation_metadata: MagicMock,
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata
        error = Exception("error")
        mock_event.side_effect = error

        response = self.client.post(
            path=self.url,
            data=PULL_REQUEST_OPENED_EVENT_EXAMPLE,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="pull_request",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=0b16e932708e7bbf258794307969f2c68d09b32b",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 500

        assert_failure_metric(mock_record, error)

    def test_edited(self, mock_get_installation_metadata: MagicMock) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        pr = PullRequest.objects.create(
            key="1",
            repository_id=self.repo.id,
            organization_id=self.project.organization.id,
        )

        response = self.client.post(
            path=self.url,
            data=PULL_REQUEST_EDITED_EVENT_EXAMPLE,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="pull_request",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=55d94c05694c3580c54ce82fc9479836447d8e4a",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        pr = PullRequest.objects.get(id=pr.id)

        assert pr.key == "1"
        assert pr.message == "new edited body"
        assert pr.title == "new edited title"
        assert pr.author is not None
        assert pr.author.name == "baxterthehacker"

    def test_closed(self, mock_get_installation_metadata: MagicMock) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PULL_REQUEST_CLOSED_EVENT_EXAMPLE,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="pull_request",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=a1b0cbbffebca2bf8db704804a4825f54ec66183",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        prs = PullRequest.objects.filter(
            repository_id=self.repo.id, organization_id=self.project.organization.id
        )

        assert len(prs) == 1

        pr = prs[0]

        assert pr.key == "1"
        assert pr.message == "new closed body"
        assert pr.title == "new closed title"
        assert pr.author is not None
        assert pr.author.name == "baxterthehacker"
        assert pr.merge_commit_sha == "0d1a26e67d8f5eaf1f6ba5c57fc3c7d91ac0fd1c"

    def test_merged_action_log_attributes_unmapped_actor_to_system(
        self, mock_get_installation_metadata: MagicMock
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata
        group = self.create_group(project=self.project, short_id=7)
        fixes_body = f"Fixes {group.qualified_short_id}"

        opened = orjson.loads(PULL_REQUEST_OPENED_EVENT_EXAMPLE)
        opened["pull_request"]["body"] = fixes_body
        merged = orjson.loads(PULL_REQUEST_CLOSED_EVENT_EXAMPLE)
        merged["pull_request"]["body"] = fixes_body
        merged["pull_request"]["merged_by"] = {"id": 999999, "login": "dependabot[bot]"}

        self._post_pull_request_event(orjson.dumps(opened))
        with capture_action_log() as log:
            self._post_pull_request_event(orjson.dumps(merged))

        log.assert_logged(
            PullRequestMergedAction,
            group_id=group.id,
            source=ActionSource.GITHUB_ENTERPRISE,
            actor=SYSTEM_ACTOR,
        )

    @patch("sentry.seer.code_review.webhooks.handlers.CodeReviewPreflightService")
    @patch(
        "sentry.integrations.github_enterprise.webhook.GitHubEnterprisePullRequestEventWebhook._handle"
    )
    def test_code_review_skipped_for_github_enterprise(
        self,
        mock_handle: MagicMock,
        mock_preflight: MagicMock,
        mock_get_installation_metadata: MagicMock,
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        response = self.client.post(
            path=self.url,
            data=PULL_REQUEST_OPENED_EVENT_EXAMPLE,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="pull_request",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=0b16e932708e7bbf258794307969f2c68d09b32b",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 204

        mock_handle.assert_called()
        mock_preflight.assert_not_called()


@patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
class IssuesEventWebhookTest(APITestCase):
    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/"
        self.metadata = {
            "url": "35.232.149.196",
            "id": "2",
            "name": "test-app",
            "webhook_secret": "b3002c3e321d4b7880360d397db2ccfd",
            "private_key": "private_key",
            "verify_ssl": True,
        }
        self.integration = self.create_integration(
            external_id="35.232.149.196:234",
            organization=self.project.organization,
            provider="github_enterprise",
            name="octocat",
            metadata={
                "domain_name": "35.232.149.196/baxterthehacker",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

    @patch("sentry.integrations.github.webhook.sync_group_assignee_inbound_by_external_actor")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_assigned_issue(
        self,
        mock_record: MagicMock,
        mock_sync: MagicMock,
        mock_get_installation_metadata: MagicMock,
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        Repository.objects.create(
            organization_id=self.project.organization.id,
            external_id="35129377",
            provider="integrations:github_enterprise",
            name="baxterthehacker/public-repo",
        )

        response = self.client.post(
            path=self.url,
            data=ISSUES_ASSIGNED_EVENT_EXAMPLE,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="issues",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=1033c96829b844b688b0a3743e66f897b9fba6c8",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        rpc_integration = integration_service.get_integration(integration_id=self.integration.id)

        mock_sync.assert_called_once_with(
            integration=rpc_integration,
            external_user_name="@octocat",
            external_issue_key="baxterthehacker/public-repo#2",
            assign=True,
            provider_event_updated_at="2015-05-05T23:40:28Z",
        )

        assert_success_metric(mock_record)

    @patch("sentry.integrations.github.webhook.sync_group_assignee_inbound_by_external_actor")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_unassigned_issue(
        self,
        mock_record: MagicMock,
        mock_sync: MagicMock,
        mock_get_installation_metadata: MagicMock,
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        Repository.objects.create(
            organization_id=self.project.organization.id,
            external_id="35129377",
            provider="integrations:github_enterprise",
            name="baxterthehacker/public-repo",
        )

        response = self.client.post(
            path=self.url,
            data=ISSUES_UNASSIGNED_EVENT_EXAMPLE,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="issues",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE="sha1=87ef6deea220a8d08099334680738c9825971fc0",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        rpc_integration = integration_service.get_integration(integration_id=self.integration.id)

        mock_sync.assert_called_once_with(
            integration=rpc_integration,
            external_user_name="",
            external_issue_key="baxterthehacker/public-repo#2",
            assign=False,
            provider_event_updated_at="2015-05-05T23:40:28Z",
        )

        assert_success_metric(mock_record)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_closed_issue(
        self, mock_record: MagicMock, mock_get_installation_metadata: MagicMock
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration_external_issue(
            group=self.group,
            integration=self.integration,
            key="baxterthehacker/public-repo#2",
        )

        with patch(
            "sentry.integrations.github_enterprise.integration.GitHubEnterpriseIntegration.sync_status_inbound"
        ) as mock_sync:
            response = self.client.post(
                path=self.url,
                data=ISSUES_CLOSED_EVENT_EXAMPLE,
                content_type="application/json",
                HTTP_X_GITHUB_EVENT="issues",
                HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
                HTTP_X_HUB_SIGNATURE="sha1=a8c4cc7514292e126df2d72119b95822e802bc2b",
                HTTP_X_GITHUB_DELIVERY=str(uuid4()),
            )

            assert response.status_code == 204
            mock_sync.assert_called_once()

        assert_success_metric(mock_record)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_reopened_issue(
        self, mock_record: MagicMock, mock_get_installation_metadata: MagicMock
    ) -> None:
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration_external_issue(
            group=self.group,
            integration=self.integration,
            key="baxterthehacker/public-repo#2",
        )

        with patch(
            "sentry.integrations.github_enterprise.integration.GitHubEnterpriseIntegration.sync_status_inbound"
        ) as mock_sync:
            response = self.client.post(
                path=self.url,
                data=ISSUES_REOPENED_EVENT_EXAMPLE,
                content_type="application/json",
                HTTP_X_GITHUB_EVENT="issues",
                HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
                HTTP_X_HUB_SIGNATURE="sha1=78d2bc40ff0a54e43b0b8339e6d4416fc3f65e1a",
                HTTP_X_GITHUB_DELIVERY=str(uuid4()),
            )

            assert response.status_code == 204
            mock_sync.assert_called_once()

        assert_success_metric(mock_record)


class GetHostTest(TestCase):
    def _make_request(self, headers: dict[str, str]) -> HttpRequest:
        factory = RequestFactory()
        request = factory.post("/", content_type="application/json")
        for key, value in headers.items():
            request.META[f"HTTP_{key.upper().replace('-', '_')}"] = value
        return request

    def test_returns_enterprise_host_header(self) -> None:
        request = self._make_request({"x-github-enterprise-host": "github.example.org"})
        assert get_host(request) == "github.example.org"

    def test_returns_ghe_cloud_host_from_tenant_header(self) -> None:
        request = self._make_request({"x-github-tenant": "acme-corp"})
        assert get_host(request) == "acme-corp.ghe.com"

    def test_enterprise_host_takes_precedence_over_tenant(self) -> None:
        request = self._make_request(
            {"x-github-enterprise-host": "github.example.org", "x-github-tenant": "acme-corp"}
        )
        assert get_host(request) == "github.example.org"

    def test_returns_none_when_no_host_headers(self) -> None:
        request = self._make_request({})
        assert get_host(request) is None


class GitHubComWebhookEndpointTest(APITestCase):
    """Tests for the dedicated github.com webhook URL."""

    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/github-com/"
        self.metadata = {
            "url": "github.com",
            "id": "2",
            "name": "test-app",
            "webhook_secret": "b3002c3e321d4b7880360d397db2ccfd",
            "private_key": "private_key",
            "verify_ssl": True,
        }

    def test_get_returns_405(self) -> None:
        response = self.client.get(self.url)
        assert response.status_code == 405

    def test_unknown_installation_returns_400(self) -> None:
        # Mirrors test_unknown_host_event: no integration registered, no metadata or secret found
        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        # Note: no X-GitHub-Enterprise-Host / X-Github-Tenant header sent (github.com doesn't send them)
        assert response.status_code == 400

    @patch("sentry.integrations.github_enterprise.webhook.metrics")
    def test_increments_routed_metric(self, mock_metrics: MagicMock) -> None:
        self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        mock_metrics.incr.assert_any_call(
            "integrations.github_enterprise.webhook.routed",
            tags={"variant": "github_com"},
        )

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_invalid_signature_returns_401(self, mock_installation: MagicMock) -> None:
        # github.com endpoint must reject a payload signed with the wrong secret with 401,
        # matching the existing GHES endpoint's contract.
        mock_installation.return_value = self.metadata
        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_HUB_SIGNATURE_256="sha256=" + "0" * 64,
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        assert response.status_code == 401

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_skips_get_host_uses_github_com(self, mock_installation: MagicMock) -> None:
        # The github.com endpoint must not call get_host(); it should resolve host="github.com"
        # directly and look up the integration accordingly.
        mock_installation.return_value = self.metadata
        self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_HUB_SIGNATURE="sha1=56a3df597e02adbc17fb617502c70e19d96a6136",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )
        # We don't care about exact status here — only that get_installation_metadata was
        # called with host="github.com", proving _get_host was bypassed.
        mock_installation.assert_called_once()
        assert mock_installation.call_args.args[1] == "github.com"


@patch("sentry.integrations.github_enterprise.client.get_jwt")
@patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
class GitHubComPushEventWebhookTest(APITestCase):
    """Full happy-path: a signed push to the github.com webhook URL writes Commit rows."""

    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/github-com/"
        self.metadata = {
            "url": "github.com",
            "id": "2",
            "name": "test-app",
            "webhook_secret": "b3002c3e321d4b7880360d397db2ccfd",
            "private_key": "private_key",
            "verify_ssl": True,
        }
        Repository.objects.create(
            organization_id=self.project.organization.id,
            external_id="35129377",
            provider="integrations:github_enterprise",
            name="baxterthehacker/public-repo",
        )

    @responses.activate
    def test_push_creates_commits(
        self,
        mock_get_installation_metadata: MagicMock,
        mock_get_jwt: MagicMock,
    ) -> None:
        mock_get_jwt.return_value = ""
        mock_get_installation_metadata.return_value = self.metadata

        self.create_integration(
            external_id="github.com:12345",
            organization=self.project.organization,
            provider="github_enterprise",
            metadata={
                "domain_name": "github.com/baxterthehacker",
                "installation_id": "12345",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )

        response = self.client.post(
            path=self.url,
            data=PUSH_EVENT_EXAMPLE_INSTALLATION,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="push",
            HTTP_X_HUB_SIGNATURE="sha1=2a0586cc46490b17441834e1e143ec3d8c1fe032",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204

        commits = list(Commit.objects.filter().select_related("author").order_by("-date_added"))
        assert len(commits) == 2
        assert commits[0].key == "133d60480286590a610a0eb7352ff6e02b9674c4"
        assert commits[0].message == "Update README.md (àgain)"
        assert commits[1].key == "0d1a26e67d8f5eaf1f6ba5c57fc3c7d91ac0fd1c"


class GitHubEnterpriseParserGitHubComTest(TestCase):
    """The hybrid-cloud parser must recognize the github.com route and resolve external_id without get_host()."""

    def test_parser_resolves_external_id_for_github_com(self) -> None:
        factory = RequestFactory()
        request = factory.post(
            "/extensions/github-enterprise/webhook/github-com/",
            data='{"installation": {"id": 42}}',
            content_type="application/json",
        )
        parser = GithubEnterpriseRequestParser(
            request=request, response_handler=lambda r: HttpResponse()
        )
        # Simulate URL resolution having set view_class on the parser
        parser.view_class = GitHubEnterpriseGitHubComWebhookEndpoint
        external_id = parser._get_external_id(event={"installation": {"id": 42}})
        assert external_id == "github.com:42"

    def test_parser_resolves_external_id_for_ghes_unchanged(self) -> None:
        factory = RequestFactory()
        request = factory.post(
            "/extensions/github-enterprise/webhook/",
            data='{"installation": {"id": 42}}',
            content_type="application/json",
            HTTP_X_GITHUB_ENTERPRISE_HOST="github.example.org",
        )
        parser = GithubEnterpriseRequestParser(
            request=request, response_handler=lambda r: HttpResponse()
        )
        parser.view_class = GitHubEnterpriseWebhookEndpoint
        external_id = parser._get_external_id(event={"installation": {"id": 42}})
        assert external_id == "github.example.org:42"


@patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
class IssueCommentEventWebhookTest(APITestCase):
    def setUp(self) -> None:
        self.url = "/extensions/github-enterprise/webhook/"
        self.secret = "b3002c3e321d4b7880360d397db2ccfd"
        self.metadata = {
            "url": "35.232.149.196",
            "id": "2",
            "name": "test-app",
            "webhook_secret": self.secret,
            "private_key": "private_key",
            "verify_ssl": True,
        }

    def _signature(self, body: bytes) -> str:
        return "sha1=" + hmac.new(self.secret.encode("utf-8"), body, hashlib.sha1).hexdigest()

    def test_handlers_are_registered(self, mock_get_installation_metadata: MagicMock) -> None:
        # Regression: GitHub Enterprise kept its own handler map that omitted these
        # events, so they were dropped before any handler ran. "issue_comment" is the
        # "@sentry review" trigger; the rest round out code-review / pr-metrics parity
        # with the GitHub.com endpoint.
        endpoint = GitHubEnterpriseWebhookEndpoint()
        assert endpoint.get_handler("issue_comment") is GitHubEnterpriseIssueCommentEventWebhook
        assert endpoint.get_handler("check_run") is GitHubEnterpriseCheckRunEventWebhook
        assert endpoint.get_handler("check_suite") is GitHubEnterpriseCheckSuiteWebhook
        assert (
            endpoint.get_handler("pull_request_review")
            is GitHubEnterprisePullRequestReviewEventWebhook
        )
        assert (
            endpoint.get_handler("pull_request_review_comment")
            is GitHubEnterprisePullRequestReviewCommentEventWebhook
        )
        assert (
            endpoint.get_handler("pull_request_review_thread")
            is GitHubEnterprisePullRequestReviewThreadEventWebhook
        )

    @patch("sentry.integrations.github.webhook.IssueCommentEventWebhook.__call__")
    def test_issue_comment_is_routed_to_handler(
        self, mock_call: MagicMock, mock_get_installation_metadata: MagicMock
    ) -> None:
        # Previously this returned 204 *without* invoking any handler (no eyes
        # reaction, no code review). It must now dispatch to the comment handler.
        mock_get_installation_metadata.return_value = self.metadata
        mock_call.return_value = None

        body = orjson.dumps({"action": "created"})

        response = self.client.post(
            path=self.url,
            data=body,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="issue_comment",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE=self._signature(body),
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204
        assert mock_call.call_count == 1

    @patch("sentry.integrations.github.webhook.CheckRunEventWebhook.__call__")
    def test_check_run_is_routed_to_handler(
        self, mock_call: MagicMock, mock_get_installation_metadata: MagicMock
    ) -> None:
        # check_run runs the richest processor set (code review + preprod + pr
        # metrics); confirm the event now reaches the handler instead of a bare 204.
        mock_get_installation_metadata.return_value = self.metadata
        mock_call.return_value = None

        body = orjson.dumps({"action": "created"})

        response = self.client.post(
            path=self.url,
            data=body,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT="check_run",
            HTTP_X_GITHUB_ENTERPRISE_HOST="35.232.149.196",
            HTTP_X_HUB_SIGNATURE=self._signature(body),
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
        )

        assert response.status_code == 204
        assert mock_call.call_count == 1


@control_silo_test
class GitHubEnterpriseControlSiloWebhookTest(TestCase):
    """Installation lifecycle webhooks are handled by the control silo."""

    url = "/extensions/github-enterprise/webhook/"
    github_com_url = "/extensions/github-enterprise/webhook/github-com/"
    secret = "b3002c3e321d4b7880360d397db2ccfd"
    metadata = {"webhook_secret": secret}

    def _post(self, *, url: str, event: str, body: bytes, **headers: str) -> HttpResponse:
        signature = hmac.new(self.secret.encode(), body, hashlib.sha1).hexdigest()
        return self.client.post(
            path=url,
            data=body,
            content_type="application/json",
            HTTP_X_GITHUB_EVENT=event,
            HTTP_X_HUB_SIGNATURE=f"sha1={signature}",
            HTTP_X_GITHUB_DELIVERY=str(uuid4()),
            **headers,
        )

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_installation_event_is_not_rejected_by_silo_check(
        self, mock_installation: MagicMock
    ) -> None:
        mock_installation.return_value = self.metadata
        body = orjson.dumps(
            {
                "action": "deleted",
                "installation": {"id": 2, "account": {"login": "example"}},
            }
        )

        response = self._post(
            url=self.url,
            event="installation",
            body=body,
            HTTP_X_GITHUB_ENTERPRISE_HOST="github.example.com",
        )

        assert response.status_code == 204
        assert response.content == b""

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_installation_repositories_event_is_not_rejected_by_silo_check(
        self, mock_installation: MagicMock
    ) -> None:
        mock_installation.return_value = self.metadata
        body = orjson.dumps(
            {
                "action": "removed",
                "installation": {"id": 2},
                "repositories_added": [],
                "repositories_removed": [{"id": 1, "full_name": "example/repo"}],
                "repository_selection": "selected",
            }
        )

        response = self._post(
            url=self.url,
            event="installation_repositories",
            body=body,
            HTTP_X_GITHUB_ENTERPRISE_HOST="github.example.com",
        )

        assert response.status_code == 204
        assert response.content == b""

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    @patch("sentry.integrations.github.webhook.GitHubIntegrationProvider.build_integration")
    def test_installation_created_does_not_create_github_cloud_integration(
        self, mock_build_integration: MagicMock, mock_installation: MagicMock
    ) -> None:
        mock_installation.return_value = self.metadata
        body = orjson.dumps(
            {
                "action": "created",
                "installation": {"id": 2, "account": {"login": "example"}},
                "sender": {"id": 1, "login": "example"},
            }
        )

        response = self._post(
            url=self.url,
            event="installation",
            body=body,
            HTTP_X_GITHUB_ENTERPRISE_HOST="github.example.com",
        )

        assert response.status_code == 204
        mock_build_integration.assert_not_called()

    @patch("sentry.integrations.github_enterprise.webhook.get_installation_metadata")
    def test_github_com_installation_event_is_not_rejected_by_silo_check(
        self, mock_installation: MagicMock
    ) -> None:
        mock_installation.return_value = self.metadata
        body = orjson.dumps(
            {
                "action": "deleted",
                "installation": {"id": 2, "account": {"login": "example"}},
            }
        )

        response = self._post(
            url=self.github_com_url,
            event="installation",
            body=body,
        )

        assert response.status_code == 204
        assert response.content == b""
