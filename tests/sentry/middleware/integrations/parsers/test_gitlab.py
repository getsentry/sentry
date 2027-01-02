from unittest.mock import MagicMock, patch

import responses
from django.db import connections, router, transaction
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.test import RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status

from fixtures.gitlab import EXTERNAL_ID, PUSH_EVENT, WEBHOOK_SECRET, WEBHOOK_TOKEN
from sentry.constants import ObjectStatus
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.integrations.gitlab.webhook_types import GITLAB_EVENT_KINDS
from sentry.integrations.gitlab.webhooks import GitlabWebhookEndpoint
from sentry.integrations.middleware.hybrid_cloud.parser import SHED_INBOUND_KILLSWITCH
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.middleware.integrations.classifications import IntegrationClassification
from sentry.middleware.integrations.parsers.gitlab import GitlabRequestParser
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.cell import override_cells
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import (
    assert_no_webhook_payloads,
    assert_webhook_payloads_for_mailbox,
    override_mailbox_bucket_count,
)
from sentry.testutils.silo import control_silo_test
from sentry.types.cell import Cell

cell = Cell("us", 1, "https://us.testserver")
cell_config = (cell,)


@control_silo_test
class GitlabRequestParserTest(TestCase):
    factory = RequestFactory()
    path = f"{IntegrationClassification.integration_prefix}gitlab/webhook/"

    def setUp(self) -> None:
        super().setUp()
        # One request never sends fast enough to earn a split. Pin the width so these
        # assertions stay about which bucket a key lands in.
        self.enterContext(override_mailbox_bucket_count(64))

    def get_response(self, req: HttpRequest) -> HttpResponse:
        return HttpResponse(status=200, content="passthrough")

    def get_integration(self) -> Integration:
        self.organization = self.create_organization(owner=self.user, cell="us")
        return self.create_integration(
            organization=self.organization,
            provider="gitlab",
            name="Example Gitlab",
            external_id=EXTERNAL_ID,
            metadata={
                "instance": "example.gitlab.com",
                "base_url": "https://example.gitlab.com",
                "domain_name": "example.gitlab.com/group-x",
                "verify_ssl": False,
                "webhook_secret": WEBHOOK_SECRET,
                "group_id": 1,
            },
        )

    def run_parser(self, request: HttpRequest) -> HttpResponseBase:
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)
        return parser.get_response()

    def test_mailbox_bucket_id(self) -> None:
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)

        assert parser.mailbox_bucket_id({"project": {"id": 15}}) == 15
        assert parser.mailbox_bucket_id({"project": {"id": "15"}}) == 15
        assert parser.mailbox_bucket_id({}) is None
        assert parser.mailbox_bucket_id({"project": {}}) is None
        assert parser.mailbox_bucket_id({"project": "sentry"}) is None
        assert parser.mailbox_bucket_id({"project": {"id": "sentry"}}) is None

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    def test_missing_x_gitlab_token(self) -> None:
        self.get_integration()
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_EVENT="lol",
        )
        response = self.run_parser(request)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert (
            response.reason_phrase == "The customer needs to set a Secret Token in their webhook."
        )

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @override_options({SHED_INBOUND_KILLSWITCH: [{"provider": "gitlab"}]})
    def test_provider_wide_shed_skips_the_routing_lookups(self) -> None:
        """A condition naming no integration_id matches on the provider alone, so the
        shed settles before the lookups — but below the token check, so an invalid
        request is still rejected without consulting the killswitch."""
        self.get_integration()
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        with CaptureQueriesContext(connections[router.db_for_read(Integration)]) as queries:
            response = self.run_parser(request)

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert not [q for q in queries.captured_queries if 'FROM "sentry_integration"' in q["sql"]]
        assert_no_webhook_payloads()

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    def test_invalid_token(self) -> None:
        self.get_integration()
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN="wrong",
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        response = self.run_parser(request)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.reason_phrase == "The customer's Secret Token is malformed."
        assert_no_webhook_payloads()

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @responses.activate
    @patch("sentry.integrations.middleware.hybrid_cloud.parser.metrics.incr")
    def test_routing_webhook_properly_no_cells(self, mock_incr: MagicMock) -> None:
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        integration = self.get_integration()
        with outbox_context(transaction.atomic(using=router.db_for_write(OrganizationIntegration))):
            # Remove all organizations from integration
            OrganizationIntegration.objects.filter(integration=integration).delete()

        parser = GitlabRequestParser(request=request, response_handler=self.get_response)

        response = parser.get_response()
        assert isinstance(response, HttpResponse)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert len(responses.calls) == 0
        assert_no_webhook_payloads()
        mock_incr.assert_any_call(
            "integrations.webhook.no_organization_integration",
            tags={"provider": "gitlab"},
            sample_rate=1.0,
        )

    @override_cells(cell_config)
    @patch("sentry.integrations.middleware.hybrid_cloud.parser.metrics.incr")
    def test_routing_webhook_pending_deletion(self, mock_incr: MagicMock) -> None:
        integration = self.get_integration()
        OrganizationIntegration.objects.get(integration=integration).update(
            status=ObjectStatus.PENDING_DELETION
        )
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        response = self.run_parser(request)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert_no_webhook_payloads()
        mock_incr.assert_any_call(
            "integrations.webhook.no_organization_integration",
            tags={"provider": "gitlab"},
            sample_rate=1.0,
        )

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @responses.activate
    def test_forwarding_reads_the_integration_once(self) -> None:
        """GitLab used to keep its own lookup cache; the base memo replaces it, and a
        query count is the only thing that notices if it stops covering this."""
        self.get_integration()
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        with CaptureQueriesContext(connections[router.db_for_read(Integration)]) as queries:
            response = self.run_parser(request)

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert (
            len([q for q in queries.captured_queries if 'FROM "sentry_integration"' in q["sql"]])
            == 1
        )

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @responses.activate
    def test_routing_webhook_properly_with_cells(self) -> None:
        integration = self.get_integration()
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)
        response = parser.get_response()

        assert isinstance(response, HttpResponse)
        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.content == b""
        assert len(responses.calls) == 0
        assert_webhook_payloads_for_mailbox(
            request=request,
            mailbox_name=f"gitlab:{integration.id}:15:push",
            cell_names=[cell.name],
        )

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @responses.activate
    def test_routing_webhook_ignores_an_unhandled_event_type(self) -> None:
        integration = self.get_integration()
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT.replace(b'"object_kind": "push"', b'"object_kind": "tag_push"'),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Tag Push Hook",
        )
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)
        response = parser.get_response()

        assert isinstance(response, HttpResponse)
        assert response.status_code == status.HTTP_202_ACCEPTED
        # An unvalidated suffix would put an arbitrary body value in the mailbox name.
        assert_webhook_payloads_for_mailbox(
            request=request,
            mailbox_name=f"gitlab:{integration.id}:15",
            cell_names=[cell.name],
        )

    def test_mailbox_event_type(self) -> None:
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)

        assert parser.mailbox_event_type({"object_kind": "merge_request"}) == "merge_request"
        assert parser.mailbox_event_type({}) is None
        assert parser.mailbox_event_type({"object_kind": 4}) is None

    def test_handled_events_all_have_a_mailbox_event_type(self) -> None:
        # A handler added without its object_kind would silently keep queuing that
        # event under the integration-level mailbox.
        assert set(GitlabWebhookEndpoint._handlers) == set(GITLAB_EVENT_KINDS)

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @responses.activate
    def test_routing_webhook_properly_with_multiple_orgs(self) -> None:
        integration = self.get_integration()
        other_org = self.create_organization(owner=self.user)
        integration.add_organization(other_org)

        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)
        response = parser.get_response()

        assert isinstance(response, HttpResponse)
        assert response.status_code == 202
        assert response.content == b""
        assert len(responses.calls) == 0
        assert_webhook_payloads_for_mailbox(
            request=request,
            mailbox_name=f"gitlab:{integration.id}:15:push",
            cell_names=[cell.name],
        )

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @responses.activate
    def test_routing_search_properly(self) -> None:
        self.get_integration()
        path = reverse(
            "sentry-extensions-gitlab-search",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "integration_id": self.integration.id,
            },
        )
        request = self.factory.post(path, data={}, content_type="application/json")
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)

        response = parser.get_response()
        assert isinstance(response, HttpResponse)
        assert response.status_code == status.HTTP_200_OK
        assert response.content == b"passthrough"
        assert len(responses.calls) == 0
        assert_no_webhook_payloads()

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    def test_get_integration_from_request(self) -> None:
        integration = self.get_integration()
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)
        result = parser.get_integration_from_request()
        assert result is not None
        assert result.id == integration.id

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    def test_get_integration_from_request_with_port_in_host(self) -> None:
        integration = self.get_integration()
        external_id = "gitlab.example.com:8443:1-1"
        integration.update(external_id=external_id)
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=f"{external_id}:{WEBHOOK_SECRET}",
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)
        result = parser.get_integration_from_request()
        assert result is not None
        assert result.id == integration.id

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    @override_cells(cell_config)
    @responses.activate
    def test_webhook_outbox_creation(self) -> None:
        request = self.factory.post(
            self.path,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        integration = self.get_integration()
        parser = GitlabRequestParser(request=request, response_handler=self.get_response)

        response = parser.get_response()

        assert isinstance(response, HttpResponse)
        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.content == b""
        assert len(responses.calls) == 0
        assert_webhook_payloads_for_mailbox(
            request=request,
            mailbox_name=f"gitlab:{integration.id}:15:push",
            cell_names=[cell.name],
        )
