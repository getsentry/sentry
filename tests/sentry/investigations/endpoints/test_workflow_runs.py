from unittest.mock import patch
from uuid import uuid4

import meteorjson as orjson
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from urllib3.response import HTTPResponse

from sentry.investigations.endpoints.workflow_runs import StartWorkflowRequest
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.workflow_client import WorkflowRunStart
from sentry.service_accounts.services.service_account import service_account_service
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    decode_viewer_context,
    encode_viewer_context,
)

POOL = "sentry.investigations.services.workflow_client.seer_autofix_default_connection_pool"
SECRET = "workflow-service-test-key-for-signed-requests"


def test_start_request_matches_the_typed_payload() -> None:
    fields = StartWorkflowRequest().fields
    assert set(fields) == set(WorkflowRunStart.__annotations__)
    assert {
        name for name, field in fields.items() if field.required
    } == WorkflowRunStart.__required_keys__


@with_feature("organizations:investigations")
class OrganizationWorkflowRunsTest(APITestCase):
    endpoint = "sentry-api-0-organization-investigation-workflow-runs"

    def test_disabled_investigations_blocks_workflow_api(self) -> None:
        self.login_as(self.user)
        url = reverse(
            "sentry-api-0-organization-investigation-workflow-run",
            args=[self.organization.slug, str(uuid4())],
        )
        with self.feature({"organizations:investigations": False}), patch(POOL) as pool:
            self.get_error_response(
                self.organization.slug,
                method="post",
                status_code=404,
                workflow="breached_metrics",
                input={},
                requestId=str(uuid4()),
            )
            assert self.client.get(url, {"activity": "1"}).status_code == 404
            assert (
                self.client.post(
                    url + "commands/", {"command": "cancel"}, format="json"
                ).status_code
                == 404
            )
            pool.urlopen.assert_not_called()

    @override_settings(DEBUG=True, SEER_API_SHARED_SECRET=SECRET)
    def test_signed_run_and_status(self) -> None:
        self.login_as(self.user)
        run_id = str(uuid4())
        accepted = {"id": run_id, "notebook": True}
        draft = {"workflow": "breached_metrics", "input": {}, "requestId": str(uuid4())}
        with patch(POOL) as pool:
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.return_value = HTTPResponse(body=orjson.dumps(accepted), status=200)
            response = self.get_success_response(
                self.organization.slug,
                method="post",
                **draft,
                monitoringProviders=[{"type": "gcp_sa_impersonation", "provider_key": "gcp"}],
            )
            assert response.data == {**accepted, "notebookId": None}
            args, kwargs = pool.urlopen.call_args
            assert args == ("POST", "/v1/automation/investigation-workflows/runs")
            viewer = decode_viewer_context(
                kwargs["headers"]["X-Viewer-Context"],
                key=SECRET,
            )
            assert viewer.organization_id == self.organization.id
            assert viewer.actor.actor_id == self.user.id
            # Connections come from Sentry, never from the caller.
            body = orjson.loads(kwargs["body"])
            assert body == {
                **draft,
                "monitoringProviders": [],
                "userOrgContext": body["userOrgContext"],
            }
            # The agents are told the organization and who started the run.
            assert body["userOrgContext"]["org_slug"] == self.organization.slug
            assert body["userOrgContext"]["user_id"] == self.user.id
            assert "all_org_projects" not in body["userOrgContext"]
            url = reverse(
                "sentry-api-0-organization-investigation-workflow-run",
                args=[self.organization.slug, run_id],
            )
            pool.urlopen.reset_mock()
            assert self.client.get(url, {"activity": "1"}).status_code == 404
            pool.urlopen.assert_not_called()
            pool.urlopen.return_value = HTTPResponse(body=b'{"status":"cancelled"}', status=200)
            assert (
                self.client.post(
                    url + "commands/", {"command": "cancel"}, format="json"
                ).status_code
                == 200
            )
            assert pool.urlopen.call_args.args == (
                "POST",
                f"/v1/automation/investigation-workflows/runs/{run_id}/commands",
            )
            assert orjson.loads(pool.urlopen.call_args.kwargs["body"]) == {
                "command": "cancel",
                "monitoringProviders": [],
            }

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    def test_start_returns_the_notebook_of_the_run(self) -> None:
        self.login_as(self.user)
        run = self.create_workflow_run(user_id=self.user.id)
        run.update(checkpoint={**run.checkpoint, "notebook_id": 4321})
        with patch(POOL) as pool:
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.return_value = HTTPResponse(
                body=orjson.dumps({"id": str(run.uuid), "notebook": True}), status=200
            )
            response = self.get_success_response(
                self.organization.slug,
                method="post",
                workflow="breached_metrics",
                input={},
                requestId=str(run.request_id),
            )
        assert response.data == {"id": str(run.uuid), "notebook": True, "notebookId": "4321"}

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    def test_start_returns_no_notebook_for_a_run_without_one(self) -> None:
        self.login_as(self.user)
        run = self.create_workflow_run(user_id=self.user.id)
        with patch(POOL) as pool:
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.return_value = HTTPResponse(
                body=orjson.dumps({"id": str(run.uuid), "notebook": False}), status=200
            )
            response = self.get_success_response(
                self.organization.slug,
                method="post",
                workflow="breached_metrics",
                input={},
                requestId=str(run.request_id),
            )
        assert response.data["notebookId"] is None

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    def test_start_does_not_return_another_organizations_notebook(self) -> None:
        self.login_as(self.user)
        other_run = WorkflowRun.objects.create(
            organization=self.create_organization(),
            uuid=uuid4(),
            request_id=uuid4(),
            user_id=self.user.id,
            definition={"name": "Example", "nodes": {}, "output": "$scan"},
            checkpoint={"status": "running", "input": {}, "max_attempts": 1, "notebook_id": 4321},
        )
        with patch(POOL) as pool:
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.return_value = HTTPResponse(
                body=orjson.dumps({"id": str(other_run.uuid), "notebook": True}), status=200
            )
            response = self.get_success_response(
                self.organization.slug,
                method="post",
                workflow="breached_metrics",
                input={},
                requestId=str(uuid4()),
            )
        assert response.data["notebookId"] is None

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    def test_start_leaves_a_refused_request_unchanged(self) -> None:
        self.login_as(self.user)
        with patch(POOL) as pool:
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.return_value = HTTPResponse(
                body=orjson.dumps({"detail": "Request ID already used."}), status=409
            )
            response = self.get_error_response(
                self.organization.slug,
                method="post",
                status_code=409,
                workflow="breached_metrics",
                input={},
                requestId=str(uuid4()),
            )
        assert response.data == {"detail": "Request ID already used."}

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    @with_feature("organizations:service-accounts")
    def test_starting_a_run_needs_seer_write(self) -> None:
        account = self.create_service_account(
            organization=self.organization, scope_list=["org:read"], all_projects=True
        )
        client = APIClient()
        client.credentials(
            HTTP_X_VIEWER_CONTEXT=encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=account.id),
                    organization_id=self.organization.id,
                ),
                key=SECRET,
            )
        )
        url = reverse(self.endpoint, args=[self.organization.slug])
        draft = {"workflow": "breached_metrics", "input": {}, "requestId": str(uuid4())}

        with patch(POOL) as pool:
            assert client.post(url, draft, format="json").status_code == 403
            pool.urlopen.assert_not_called()

            with outbox_runner():
                service_account_service.update_service_account(
                    organization_id=self.organization.id,
                    service_account_id=account.id,
                    scope_list=["org:read", "seer:write"],
                    project_ids=[],
                    all_projects=True,
                )
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.return_value = HTTPResponse(
                body=orjson.dumps({"id": str(uuid4()), "notebook": True}), status=200
            )
            response = client.post(url, draft, format="json")
            assert response.status_code == 200, response.data

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    @with_feature("organizations:service-accounts")
    def test_service_account_reads_only_its_own_runs(self) -> None:
        account = self.create_service_account(
            organization=self.organization, scope_list=["org:read"], all_projects=True
        )
        run = self.create_workflow_run(service_account_id=account.id)
        users_run = self.create_workflow_run(user_id=self.user.id)
        client = APIClient()
        client.credentials(
            HTTP_X_VIEWER_CONTEXT=encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=account.id),
                    organization_id=self.organization.id,
                ),
                key=SECRET,
            )
        )

        def url(run: WorkflowRun) -> str:
            return reverse(
                "sentry-api-0-organization-investigation-workflow-run",
                args=[self.organization.slug, str(run.uuid)],
            )

        response = client.get(url(run))
        assert response.status_code == 200, response.data
        assert response.data["id"] == str(run.uuid)
        assert client.get(url(users_run)).status_code == 404
        self.login_as(self.user)
        assert self.client.get(url(run)).status_code == 404

        # An unbound run has no persisted project scope for a restricted account to match.
        with outbox_runner():
            service_account_service.update_service_account(
                organization_id=self.organization.id,
                service_account_id=account.id,
                scope_list=["org:read"],
                project_ids=[self.project.id],
                all_projects=False,
            )
        assert client.get(url(run)).status_code == 404

    def create_workflow_run(self, **owner: int) -> WorkflowRun:
        return WorkflowRun.objects.create(
            organization=self.organization,
            uuid=uuid4(),
            request_id=uuid4(),
            definition={"name": "Example", "nodes": {}, "output": "$scan"},
            checkpoint={"status": "running", "input": {}, "max_attempts": 1},
            **owner,
        )
