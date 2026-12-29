from time import time
from typing import Any
from unittest import mock

import responses

from fixtures.vsts import WORK_ITEM_RESPONSE
from sentry.integrations.example.integration import ExampleIntegration
from sentry.integrations.gitlab.client import GitLabApiClient
from sentry.integrations.mixins.issues import add_user_attribution
from sentry.integrations.models import Integration
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import EventLifecycleOutcome
from sentry.locks import locks
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.grouplink import GroupLink
from sentry.models.organization import Organization
from sentry.shared_integrations.exceptions import (
    ApiError,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationFormError,
    ProxiedApiHostError,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.factories import EventType
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.skips import requires_snuba
from sentry.types.activity import ActivityType
from sentry.users.models.user import User
from sentry.users.services.user_option import get_option_from_list, user_option_service
from sentry.utils.http import absolute_uri
from sentry.utils.locking.lock import Lock

pytestmark = [requires_snuba]


def raise_integration_form_error(*args: Any, **kwargs: Any) -> None:
    raise IntegrationFormError(field_errors={"foo": "Invalid foo provided"})


def raise_integration_error(*args: Any, **kwargs: Any) -> None:
    raise IntegrationError("The whole operation was invalid")


def raise_integration_error_from_not_found(*args: Any, **kwargs: Any) -> None:
    try:
        raise ApiError("Not Found", code=404)
    except ApiError:
        raise IntegrationError("Not found")


def raise_integration_installation_configuration_error(*args: Any, **kwargs: Any) -> None:
    raise IntegrationConfigurationError("Repository has no issue tracker.")


class GroupIntegrationDetailsTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.min_ago = before_now(minutes=1)
        self.event = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": self.min_ago.isoformat(),
                "message": "message",
            },
            project_id=self.project.id,
            default_event_type=EventType.DEFAULT,
        )
        assert self.event.group is not None
        self.group = self.event.group

    def assert_metric_recorded(
        self, mock_metric_method: Any, expected_exc: type[Exception], exc_args: Any | None = None
    ) -> None:
        assert mock_metric_method.call_count == 1
        mock_metric_method.assert_called_with(mock.ANY)
        call_arg = mock_metric_method.call_args_list[0][0][0]
        assert isinstance(call_arg, expected_exc)

        if exc_args:
            assert call_arg.args == (exc_args,)

    def test_simple_get_link(self) -> None:
        self.login_as(user=self.user)
        org = self.organization
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/?action=link"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.get(path)
            provider = integration.get_provider()
            assert provider.metadata is not None

            assert response.data == {
                "id": str(integration.id),
                "name": integration.name,
                "icon": integration.metadata.get("icon"),
                "domainName": integration.metadata.get("domain_name"),
                "accountType": integration.metadata.get("account_type"),
                "scopes": integration.metadata.get("scopes"),
                "outOfDate": None,
                "missingFeatures": None,
                "status": integration.get_status_display(),
                "provider": {
                    "key": provider.key,
                    "slug": provider.key,
                    "name": provider.name,
                    "canAdd": provider.can_add,
                    "canDisable": provider.can_disable,
                    "features": sorted(f.value for f in provider.features),
                    "aspects": provider.metadata.aspects,
                },
                "linkIssueConfig": [
                    {"default": "", "type": "string", "name": "externalIssue", "label": "Issue"},
                    {
                        "choices": [("1", "Project 1"), ("2", "Project 2")],
                        "label": "Project",
                        "name": "project",
                        "type": "select",
                    },
                ],
            }

    def test_simple_get_create(self) -> None:
        self.login_as(user=self.user)
        org = self.organization
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )
        group = self.group

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/?action=create"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.get(path)
            provider = integration.get_provider()
            assert provider.metadata is not None

            assert response.data == {
                "id": str(integration.id),
                "name": integration.name,
                "icon": integration.metadata.get("icon"),
                "domainName": integration.metadata.get("domain_name"),
                "accountType": integration.metadata.get("account_type"),
                "scopes": integration.metadata.get("scopes"),
                "outOfDate": None,
                "missingFeatures": None,
                "status": integration.get_status_display(),
                "provider": {
                    "key": provider.key,
                    "slug": provider.key,
                    "name": provider.name,
                    "canAdd": provider.can_add,
                    "canDisable": provider.can_disable,
                    "features": sorted(f.value for f in provider.features),
                    "aspects": provider.metadata.aspects,
                },
                "createIssueConfig": [
                    {
                        "default": "message",
                        "type": "string",
                        "name": "title",
                        "label": "Title",
                        "required": True,
                    },
                    {
                        "default": (
                            "Sentry Issue: [%s](%s)\n\n```\n"
                            "Stacktrace (most recent call first):\n\n  "
                            'File "sentry/models/foo.py", line 29, in build_msg\n    '
                            "string_max_length=self.string_max_length)\n\nmessage\n```"
                        )
                        % (
                            group.qualified_short_id,
                            absolute_uri(
                                group.get_absolute_url(params={"referrer": "example_integration"})
                            ),
                        ),
                        "type": "textarea",
                        "name": "description",
                        "label": "Description",
                        "autosize": True,
                        "maxRows": 10,
                    },
                    {
                        "choices": [("1", "Project 1"), ("2", "Project 2")],
                        "type": "select",
                        "name": "project",
                        "label": "Project",
                    },
                ],
            }

    def test_get_create_with_error(self) -> None:
        self.login_as(user=self.user)
        org = self.organization
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/?action=create"

        with self.feature("organizations:integrations-issue-basic"):
            with mock.patch.object(
                ExampleIntegration, "get_create_issue_config", side_effect=IntegrationError("oops")
            ):
                response = self.client.get(path)

                assert response.status_code == 400
                assert response.data == {"detail": "oops"}

    def test_get_feature_disabled(self) -> None:
        self.login_as(user=self.user)
        org = self.organization
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/?action=create"

        with self.feature(
            {
                "organizations:integrations-issue-basic": False,
                "organizations:integrations-issue-sync": False,
            }
        ):
            response = self.client.get(path)
        assert response.status_code == 400
        assert response.data["detail"] == "Your organization does not have access to this feature."

    def assert_correctly_linked(
        self, group: Group, external_issue_id: str, integration: Integration, org: Organization
    ) -> None:
        external_issue = ExternalIssue.objects.get(
            key=external_issue_id, integration_id=integration.id, organization_id=org.id
        )
        assert external_issue.title == "This is a test external issue title"
        assert external_issue.description == "This is a test external issue description"
        assert GroupLink.objects.filter(
            linked_type=GroupLink.LinkedType.issue,
            group_id=group.id,
            linked_id=external_issue.id,
        ).exists()

        activity = Activity.objects.filter(type=ActivityType.CREATE_ISSUE.value).order_by("id")[0]
        assert activity.project_id == group.project_id
        assert activity.group_id == group.id
        assert activity.ident is None
        assert activity.user_id == self.user.id
        assert activity.data == {
            "title": "This is a test external issue title",
            "provider": "Example",
            "location": f"https://example/issues/{external_issue_id}",
            "label": f"display name: {external_issue_id}",
            "new": False,
        }

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_simple_put(self, mock_record_event: mock.MagicMock) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(path, data={"externalIssue": "APP-123"})

            assert response.status_code == 201
            self.assert_correctly_linked(group, "APP-123", integration, org)

        mock_record_event.assert_called_with(EventLifecycleOutcome.SUCCESS, None, False, None)

    @responses.activate
    def test_put_github_issue_url(self) -> None:
        self.login_as(self.user)
        for provider, domain, api_url, issue_path in (
            ("github", "github.com", "https://api.github.com", "issues/321"),
            ("github", "github.com", "https://api.github.com", "pull/321/changes"),
            (
                "github_enterprise",
                "github.example.com",
                "https://github.example.com/api/v3",
                "pull/321",
            ),
        ):
            metadata: dict[str, Any] = {
                "domain_name": f"{domain}/example",
                "access_token": "access-token",
                "expires_at": "3000-01-01T00:00:00Z",
                "installation": {"id": 2, "private_key": "private-key", "verify_ssl": True},
            }
            integration = self.create_integration(
                organization=self.organization,
                provider=provider,
                external_id=f"{provider}:{issue_path}",
                name="example",
                metadata=metadata,
            )
            self.create_repo(
                name="example/repo", project=self.project, integration_id=integration.id
            )
            responses.get(
                f"{api_url}/repos/example/repo/issues/321",
                json={
                    "number": 321,
                    "title": "Existing issue",
                    "body": "Description",
                    "html_url": f"https://{domain}/example/repo/{issue_path.removesuffix('/changes')}",
                },
            )
            group = self.create_group(project=self.project)
            path = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/integrations/{integration.id}/"
            with self.feature("organizations:integrations-issue-basic"):
                response = self.client.put(
                    path,
                    data={"externalIssue": f"https://{domain}/EXAMPLE/Repo/{issue_path}"},
                )
            assert response.status_code == 201, response.content
            assert response.data["key"] == "example/repo#321"
            assert GroupLink.objects.filter(
                group_id=group.id,
                linked_id=response.data["id"],
                linked_type=GroupLink.LinkedType.issue,
                relationship=GroupLink.Relationship.references,
            ).exists()
            org_integration = integration_service.get_organization_integration(
                integration_id=integration.id, organization_id=self.organization.id
            )
            assert org_integration is not None
            assert org_integration.config["project_issue_defaults"][str(self.project.id)] == {
                "repo": "example/repo"
            }
        assert len(responses.calls) == 3

    @responses.activate
    def test_put_github_issue_url_without_domain_name(self) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.organization,
            provider="github",
            external_id="github-installation",
            name="example",
            metadata={
                "access_token": "access-token",
                "expires_at": "3000-01-01T00:00:00Z",
            },
        )
        self.create_repo(name="example/repo", project=self.project, integration_id=integration.id)
        responses.get(
            "https://api.github.com/repos/example/repo/issues/321",
            json={
                "number": 321,
                "title": "Existing issue",
                "body": "Description",
                "html_url": "https://github.com/example/repo/issues/321",
            },
        )
        group = self.create_group(project=self.project)
        path = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/integrations/{integration.id}/"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(
                path, data={"externalIssue": "https://github.com/EXAMPLE/Repo/issues/321"}
            )

        assert response.status_code == 201, response.content
        assert response.data["key"] == "example/repo#321"
        assert GroupLink.objects.filter(
            group_id=group.id,
            linked_id=response.data["id"],
            linked_type=GroupLink.LinkedType.issue,
            relationship=GroupLink.Relationship.references,
        ).exists()

    @responses.activate
    @mock.patch("sentry.integrations.utils.metrics.metrics.incr")
    @mock.patch("sentry.integrations.utils.metrics.sentry_sdk.capture_exception")
    def test_put_github_enterprise_issue_url_without_hostname(
        self, mock_capture_exception: mock.MagicMock, mock_incr: mock.MagicMock
    ) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.organization,
            provider="github_enterprise",
            external_id="enterprise-installation",
            name="example",
            metadata={},
        )
        self.create_repo(name="example/repo", project=self.project, integration_id=integration.id)
        group = self.create_group(project=self.project)
        path = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/integrations/{integration.id}/"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(
                path, data={"externalIssue": "https://github.com/example/repo/issues/321"}
            )

        assert response.status_code == 400, response.content
        assert not GroupLink.objects.filter(group_id=group.id).exists()
        mock_capture_exception.assert_not_called()
        mock_incr.assert_any_call("integrations.slo.halted", tags=mock.ANY, sample_rate=1.0)

    @responses.activate
    def test_put_azure_issue_url(self) -> None:
        self.login_as(self.user)
        identity = self.create_identity(
            user=self.user,
            identity_provider=self.create_identity_provider(type="vsts"),
            external_id="vsts",
            data={"access_token": "access-token", "expires": time() + 3600},
        )
        integration = self.create_integration(
            organization=self.organization,
            provider="vsts",
            external_id="vsts:1",
            name="fabrikam-fiber-inc",
            metadata={"domain_name": "https://Fabrikam-Fiber-Inc.VisualStudio.COM/"},
            oi_params={"default_auth_id": identity.id},
        )
        responses.get(
            "https://fabrikam-fiber-inc.visualstudio.com/_apis/wit/workitems/309",
            body=WORK_ITEM_RESPONSE,
            content_type="application/json",
        )

        with self.feature("organizations:integrations-issue-basic"):
            for url in (
                "https://fabrikam-fiber-inc.visualstudio.com/project/_workitems/edit/309",
                "https://dev.azure.com/FABRIKAM-FIBER-INC/project/_workitems/edit/309?view=1",
            ):
                group = self.create_group(project=self.project)
                path = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/integrations/{integration.id}/"
                response = self.client.put(path, data={"externalIssue": url})
                assert response.status_code == 201
                assert response.data["key"] == "309"
                assert GroupLink.objects.filter(
                    group_id=group.id,
                    linked_id=response.data["id"],
                    linked_type=GroupLink.LinkedType.issue,
                    relationship=GroupLink.Relationship.references,
                ).exists()
        assert len(responses.calls) == 2

    @responses.activate
    def test_put_jira_issue_url(self) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.organization,
            provider="jira",
            external_id="jira:1",
            metadata={
                "base_url": "https://example.atlassian.net",
                "shared_secret": "shared-secret",
            },
        )
        responses.get(
            "https://example.atlassian.net/rest/api/2/issue/ABC-123",
            json={"id": "10001", "fields": {"summary": "Existing issue", "description": "Details"}},
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(
                path,
                data={"externalIssue": "\u00a0https://example.atlassian.net/browse/abc-123\u00a0"},
            )
            repeated = self.client.put(path, data={"externalIssue": "ABC-123"})
        assert response.status_code == 201
        assert "changed" not in response.data
        assert response.data["key"] == "ABC-123"
        assert repeated.status_code == 200
        assert repeated.data == response.data
        assert GroupLink.objects.filter(
            group_id=self.group.id,
            linked_id=response.data["id"],
            linked_type=GroupLink.LinkedType.issue,
            relationship=GroupLink.Relationship.references,
        ).exists()
        assert len(responses.calls) == 2

    @responses.activate
    def test_put_jira_issue_url_rejects_invalid_urls(self) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.organization,
            provider="jira",
            external_id="jira:1",
            metadata={"base_url": "https://example.atlassian.net"},
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            for url in ("https://other.atlassian.net/browse/ABC-123", "https://["):
                response = self.client.put(path, data={"externalIssue": url})
                assert response.status_code == 400
        assert not responses.calls
        assert not GroupLink.objects.filter(group_id=self.group.id).exists()

    @mock.patch.object(ExampleIntegration, "get_issue")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_put_get_issue_raises_exception(
        self, mock_record_failure: Any, mock_record_halt: Any, mock_get_issue: Any
    ) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            # Test with IntegrationFormError
            mock_get_issue.side_effect = raise_integration_form_error
            response = self.client.put(path, data={"externalIssue": "APP-123"})
            assert response.status_code == 400

            mock_record_halt.assert_called_once_with(mock.ANY)

            call_arg = mock_record_halt.call_args_list[0][0][0]
            assert isinstance(call_arg, IntegrationFormError)
            assert call_arg.field_errors == {"foo": "Invalid foo provided"}

            # Test with IntegrationError
            mock_get_issue.side_effect = raise_integration_error
            response = self.client.put(path, data={"externalIssue": "APP-123"})
            assert response.status_code == 400

            mock_record_failure.assert_called_once_with(mock.ANY)
            call_arg = mock_record_failure.call_args_list[0][0][0]
            assert isinstance(call_arg, IntegrationError)
            assert call_arg.args == ("The whole operation was invalid",)

    def _put_github_issue_with_error(self, status: int) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.organization,
            provider="github",
            external_id="github:1",
            name="example",
            metadata={
                "domain_name": "github.com/example",
                "access_token": "access-token",
                "expires_at": "3000-01-01T00:00:00Z",
            },
        )
        self.create_repo(name="example/repo", project=self.project, integration_id=integration.id)
        responses.get(
            "https://api.github.com/repos/example/repo/issues/321",
            status=status,
            json={"message": "error"},
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(path, data={"repo": "example/repo", "externalIssue": "321"})
        assert response.status_code == 400, response.content

    @responses.activate
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_put_github_issue_forbidden_halts(
        self, mock_record_failure: mock.MagicMock, mock_record_halt: mock.MagicMock
    ) -> None:
        self._put_github_issue_with_error(403)

        mock_record_failure.assert_not_called()
        mock_record_halt.assert_called_once_with(
            mock.ANY, extra={"broken_integration_reason": "unauthorized"}
        )

    @responses.activate
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_put_github_issue_not_found_halts(
        self, mock_record_failure: mock.MagicMock, mock_record_halt: mock.MagicMock
    ) -> None:
        self._put_github_issue_with_error(404)

        mock_record_failure.assert_not_called()
        mock_record_halt.assert_called_once_with(
            mock.ANY, extra={"broken_integration_reason": "not_found"}
        )

    @responses.activate
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_put_github_issue_server_error_fails(
        self, mock_record_failure: mock.MagicMock, mock_record_halt: mock.MagicMock
    ) -> None:
        self._put_github_issue_with_error(500)

        mock_record_halt.assert_not_called()
        self.assert_metric_recorded(mock_record_failure, IntegrationError)

    @mock.patch.object(
        ExampleIntegration, "after_link_issue", side_effect=raise_integration_error_from_not_found
    )
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_put_after_link_not_found_fails(
        self, mock_record_failure: Any, mock_record_halt: Any, mock_after_link_issue: Any
    ) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(path, data={"externalIssue": "APP-123"})
        assert response.status_code == 400

        mock_record_halt.assert_not_called()
        self.assert_metric_recorded(mock_record_failure, IntegrationError, "Not found")

    @mock.patch.object(ExampleIntegration, "after_link_issue")
    @mock.patch("sentry.issues.endpoints.group_integration_details.publish_action")
    def test_put_group_link_already_exists(
        self, mock_publish_action: mock.MagicMock, mock_after_link: mock.MagicMock
    ) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(path, data={"externalIssue": "APP-123"})

            assert response.status_code == 201
            assert "changed" not in response.data
            first_link = response.data
            self.assert_correctly_linked(group, "APP-123", integration, org)

            response = self.client.put(path, data={"externalIssue": "APP-123"})
            assert response.status_code == 200
            assert response.data == first_link

        mock_after_link.assert_called_once()
        mock_publish_action.assert_called_once()
        assert (
            Activity.objects.filter(group=group, type=ActivityType.CREATE_ISSUE.value).count() == 1
        )

    @mock.patch.object(ExampleIntegration, "after_link_issue")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_put_link_in_progress(
        self, mock_record_event: mock.MagicMock, mock_after_link: mock.MagicMock
    ) -> None:
        self.login_as(user=self.user)
        integration = self.create_integration(
            organization=self.organization, provider="example", external_id="example:1"
        )
        external_issue = self.create_integration_external_issue(
            group=self.create_group(), integration=integration, key="APP-123"
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        with (
            self.feature("organizations:integrations-issue-basic"),
            locks.get(
                f"external-issue-link:{self.organization.id}:{integration.id}:{external_issue.key}",
                duration=300,
            ).acquire(),
        ):
            response = self.client.put(path, data={"externalIssue": "APP-123"})

        assert response.status_code == 409
        mock_record_event.assert_called_with(EventLifecycleOutcome.HALTED, mock.ANY, False, None)
        mock_after_link.assert_not_called()
        assert not GroupLink.objects.get_group_issues(self.group).exists()

    def test_put_refetches_external_issue_after_concurrent_unlink(self) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.organization, provider="example", external_id="example:1"
        )
        external_issue = self.create_integration_external_issue(
            group=self.group, integration=integration, key="APP-123"
        )
        previous_id = external_issue.id
        lock = locks.get(
            f"external-issue-link:{self.organization.id}:{integration.id}:{external_issue.key}",
            duration=300,
        )

        def unlink_before_lock(*args: Any, **kwargs: Any) -> Lock:
            GroupLink.objects.get_group_issues(self.group).delete()
            external_issue.delete()
            return lock

        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        with (
            self.feature("organizations:integrations-issue-basic"),
            mock.patch(
                "sentry.issues.endpoints.group_integration_details.locks.get",
                side_effect=unlink_before_lock,
            ),
        ):
            response = self.client.put(path, data={"externalIssue": "APP-123"})

        assert response.status_code == 201, response.content
        linked = GroupLink.objects.get_group_issues(self.group).get()
        assert linked.linked_id == response.data["id"]
        assert linked.linked_id != previous_id
        assert ExternalIssue.objects.filter(
            organization=self.organization, integration_id=integration.id, id=linked.linked_id
        ).exists()

    @mock.patch.object(ExampleIntegration, "after_link_issue")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_put_group_after_link_raises_exception(
        self, mock_record_failure: Any, mock_record_halt: Any, mock_after_link_issue: Any
    ) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            # Test with IntegrationFormError
            mock_after_link_issue.side_effect = raise_integration_form_error
            response = self.client.put(path, data={"externalIssue": "APP-123"})
            assert response.status_code == 400

            self.assert_metric_recorded(
                mock_record_halt, IntegrationFormError, str({"foo": "Invalid foo provided"})
            )

            # Test with IntegrationError
            mock_after_link_issue.side_effect = raise_integration_error
            response = self.client.put(path, data={"externalIssue": "APP-123"})
            assert response.status_code == 400

            self.assert_metric_recorded(
                mock_record_failure, IntegrationError, "The whole operation was invalid"
            )

    @mock.patch.object(
        ExampleIntegration,
        "after_link_issue",
        side_effect=raise_integration_installation_configuration_error,
    )
    @mock.patch("sentry.integrations.utils.metrics.metrics.incr")
    @mock.patch("sentry.integrations.utils.metrics.sentry_sdk.capture_exception")
    def test_put_after_link_configuration_error_does_not_capture_exception(
        self,
        mock_capture_exception: mock.MagicMock,
        mock_incr: mock.MagicMock,
        mock_after_link_issue: mock.MagicMock,
    ) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.organization,
            provider="example",
            name="Example",
            external_id="example:1",
        )
        group = self.create_group()
        path = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/integrations/{integration.id}/"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(path, data={"externalIssue": "APP-123"})

        assert response.status_code == 400
        assert not GroupLink.objects.filter(group_id=group.id).exists()
        mock_capture_exception.assert_not_called()
        mock_incr.assert_any_call("integrations.slo.halted", tags=mock.ANY, sample_rate=1.0)

    def test_put_feature_disabled(self) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"

        with self.feature(
            {
                "organizations:integrations-issue-basic": False,
                "organizations:integrations-issue-sync": False,
            }
        ):
            response = self.client.put(path, data={"externalIssue": "APP-123"})
        assert response.status_code == 400
        assert response.data["detail"] == "Your organization does not have access to this feature."

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_simple_post(self, mock_record_event: mock.MagicMock) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.post(path, data={})
            assert response.status_code == 400
            assert response.data["non_field_errors"] == ["Assignee is required"]

            response = self.client.post(path, data={"assignee": "foo@sentry.io"})
            assert response.status_code == 201

            assert get_option_from_list(
                user_option_service.get_many(
                    filter={"user_ids": [self.user.id], "project_id": group.project_id}
                ),
                key="issue:defaults",
            ) == {"example": {}}

            external_issue = ExternalIssue.objects.get(
                key="APP-123", integration_id=integration.id, organization_id=org.id
            )
            assert external_issue.description == "This is a test external issue description"
            assert external_issue.title == "This is a test external issue title"

            assert GroupLink.objects.filter(
                linked_type=GroupLink.LinkedType.issue,
                group_id=group.id,
                linked_id=external_issue.id,
            ).exists()

            activity = Activity.objects.filter(type=ActivityType.CREATE_ISSUE.value).order_by("id")[
                0
            ]
            assert activity.project_id == group.project_id
            assert activity.group_id == group.id
            assert activity.ident is None
            assert activity.user_id == self.user.id
            assert activity.data == {
                "title": "This is a test external issue title",
                "provider": "Example",
                "location": "https://example/issues/APP-123",
                "label": "display name: APP-123",
                "new": True,
            }

            mock_record_event.assert_called_with(EventLifecycleOutcome.SUCCESS, None, False, None)

    @mock.patch.object(ExampleIntegration, "create_issue")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_post_raises_issue_creation_exception(
        self, mock_record_failure: Any, mock_record_halt: Any, mock_create_issue: Any
    ) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            mock_create_issue.side_effect = raise_integration_error
            response = self.client.post(path, data={})
            assert response.status_code == 400

            assert mock_record_failure.call_count == 1

            self.assert_metric_recorded(
                mock_record_failure, IntegrationError, "The whole operation was invalid"
            )

            mock_create_issue.side_effect = raise_integration_form_error

            response = self.client.post(path, data={})
            assert response.status_code == 400

            self.assert_metric_recorded(
                mock_record_halt, IntegrationFormError, str({"foo": "Invalid foo provided"})
            )

    @mock.patch.object(ExampleIntegration, "create_issue")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_post_raises_issue_creation_exception_with_integration_installation_configuration_error(
        self, mock_record_failure: Any, mock_record_halt: Any, mock_create_issue: Any
    ) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            mock_create_issue.side_effect = raise_integration_installation_configuration_error

            response = self.client.post(path, data={})
            assert response.status_code == 400

            self.assert_metric_recorded(
                mock_record_halt,
                IntegrationConfigurationError,
                "Repository has no issue tracker.",
            )

    def _post_gitlab_issue_with_error(self, error: ApiError) -> None:
        self.login_as(self.user)
        integration, _, _, _ = self.create_identity_integration(
            user=self.user,
            organization=self.organization,
            integration_params={
                "provider": "gitlab",
                "external_id": "gitlab.example.com:group",
                "metadata": {
                    "base_url": "https://gitlab.example.com",
                    "domain_name": "gitlab.example.com/group",
                    "verify_ssl": True,
                },
            },
            identity_params={
                "external_id": "gitlab123",
                "data": {"access_token": "access-token"},
            },
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        with (
            self.feature("organizations:integrations-issue-basic"),
            mock.patch.object(GitLabApiClient, "create_issue", side_effect=error),
        ):
            response = self.client.post(
                path, data={"project": "1", "title": "title", "description": "description"}
            )
        assert response.status_code == 400, response.content

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_post_gitlab_host_unreachable_halts(
        self, mock_record_failure: mock.MagicMock, mock_record_halt: mock.MagicMock
    ) -> None:
        self._post_gitlab_issue_with_error(
            ProxiedApiHostError(
                "Unable to reach host: gitlab.example.com",
                url="https://gitlab.example.com/api/v4/projects/1/issues",
            )
        )

        mock_record_failure.assert_not_called()
        mock_record_halt.assert_called_once_with(
            mock.ANY, extra={"broken_integration_reason": "host_unreachable"}
        )

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_halt")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_failure")
    def test_post_gitlab_server_error_fails(
        self, mock_record_failure: mock.MagicMock, mock_record_halt: mock.MagicMock
    ) -> None:
        self._post_gitlab_issue_with_error(ApiError("Internal Server Error", code=500))

        mock_record_halt.assert_not_called()
        self.assert_metric_recorded(mock_record_failure, IntegrationError)

    def _create_issue_description(self, user: User, description: str) -> str:
        """Create an external issue as the user and return the description the provider got."""
        self.login_as(user)
        integration = self.create_integration(
            organization=self.organization, provider="example", external_id="example:1"
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        issue = {"key": "APP-123", "title": "title", "description": "description"}
        with (
            self.feature("organizations:integrations-issue-basic"),
            mock.patch.object(ExampleIntegration, "create_issue", return_value=issue) as create,
        ):
            response = self.client.post(path, data={"description": description})

        assert response.status_code == 201, response.content
        return create.call_args.args[0]["description"]

    def test_post_attributes_issue_to_user(self) -> None:
        user = self.create_user(name="Jane  Doe\n")
        self.create_member(user=user, organization=self.organization, teams=[self.team])

        assert self._create_issue_description(user, "Something broke") == (
            "Something broke\n\n_Created by Sentry on behalf of Jane Doe_"
        )

    def test_post_does_not_expose_email_of_user_without_name(self) -> None:
        user = self.create_user(email="jane@example.com", name="")
        self.create_member(user=user, organization=self.organization, teams=[self.team])

        assert self._create_issue_description(user, "Something broke") == "Something broke"

    def test_post_does_not_expose_email_stored_as_name(self) -> None:
        user = self.create_user(email="jane@example.com", name="jane@example.com")
        self.create_member(user=user, organization=self.organization, teams=[self.team])

        assert self._create_issue_description(user, "Something broke") == "Something broke"

    def test_user_attribution_with_null_name(self) -> None:
        # The test database rejects a null name, so set it only in memory.
        user = self.create_user()
        with mock.patch.object(user, "name", None):
            assert add_user_attribution("Something broke", user) == "Something broke"

    def test_post_leaves_empty_description_for_provider_to_validate(self) -> None:
        user = self.create_user(name="Jane Doe")
        self.create_member(user=user, organization=self.organization, teams=[self.team])

        assert self._create_issue_description(user, "") == ""

    @mock.patch.object(ExampleIntegration, "after_link_issue")
    def test_put_attributes_comment_to_user(self, mock_after_link: mock.MagicMock) -> None:
        user = self.create_user(name="Jane Doe")
        self.create_member(user=user, organization=self.organization, teams=[self.team])
        self.login_as(user)
        integration = self.create_integration(
            organization=self.organization, provider="example", external_id="example:1"
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/"
        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.put(
                path, data={"externalIssue": "APP-123", "comment": "Same bug"}
            )

        assert response.status_code == 201, response.content
        assert mock_after_link.call_args.kwargs["data"]["comment"] == (
            "Same bug\n\n_Created by Sentry on behalf of Jane Doe_"
        )

    def test_post_feature_disabled(self) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/"

        with self.feature(
            {
                "organizations:integrations-issue-basic": False,
                "organizations:integrations-issue-sync": False,
            }
        ):
            response = self.client.post(path, data={})
        assert response.status_code == 400
        assert response.data["detail"] == "Your organization does not have access to this feature."

    def test_simple_delete(self) -> None:
        self.organization.update_option("sentry:events_member_admin", False)
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        token = self.create_user_auth_token(user=member, scope_list=["event:write"])
        group = self.group
        integration = self.create_integration(
            organization=self.organization, provider="example", external_id="example:1"
        )
        external_issue = self.create_integration_external_issue(
            group=group, integration=integration, key="APP-123"
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/integrations/{integration.id}/?externalIssue={external_issue.id}"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.delete(path, HTTP_AUTHORIZATION=f"Bearer {token.token}")
            repeated = self.client.delete(path, HTTP_AUTHORIZATION=f"Bearer {token.token}")

        assert response.status_code == 204, response.content
        assert repeated.status_code == 204, repeated.content
        assert not ExternalIssue.objects.filter(id=external_issue.id).exists()
        assert not GroupLink.objects.get_group_issues(group, external_issue.id).exists()
        assert Group.objects.get(id=group.id).status == group.status

    def test_delete_with_non_integer_external_issue_id(self) -> None:
        self.login_as(user=self.user)
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/1/?externalIssue=invalid"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.delete(path)

        assert response.status_code == 400

    def test_delete_with_out_of_range_external_issue_id(self) -> None:
        self.login_as(user=self.user)
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/1/?externalIssue=999999999999999999999"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.delete(path)

        assert response.status_code == 400

    def test_delete_feature_disabled(self) -> None:
        self.login_as(user=self.user)
        org = self.organization
        group = self.create_group()
        integration = self.create_integration(
            organization=org, provider="example", name="Example", external_id="example:1"
        )

        external_issue = ExternalIssue.objects.get_or_create(
            organization_id=org.id, integration_id=integration.id, key="APP-123"
        )[0]

        GroupLink.objects.get_or_create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.issue,
            linked_id=external_issue.id,
            relationship=GroupLink.Relationship.references,
        )[0]

        path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/?externalIssue={external_issue.id}"

        with self.feature(
            {
                "organizations:integrations-issue-basic": False,
                "organizations:integrations-issue-sync": False,
            }
        ):
            response = self.client.delete(path)
        assert response.status_code == 400
        assert response.data["detail"] == "Your organization does not have access to this feature."

    def test_delete_absent_link_checks_integration_organization(self) -> None:
        self.login_as(self.user)
        integration = self.create_integration(
            organization=self.create_organization(owner=self.user),
            provider="example",
            external_id="example:other",
        )
        path = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/integrations/{integration.id}/?externalIssue=99999"

        with self.feature("organizations:integrations-issue-basic"):
            response = self.client.delete(path)

        assert response.status_code == 404

    def test_default_project(self) -> None:
        def assert_default_project(
            path: str, action: str, expected_project_field: dict[str, Any]
        ) -> None:
            response = self.client.get(path)
            assert response.status_code == 200
            if action == "create":
                fields = response.data["createIssueConfig"]
            else:
                fields = response.data["linkIssueConfig"]
            assert response.data["id"] == str(integration.id)
            for field in fields:
                if field["name"] == "project":
                    project_field = field
                    assert project_field == expected_project_field
                    break

        self.login_as(user=self.user)
        org = self.organization
        event = self.store_event(
            data={"event_id": "b" * 32, "timestamp": self.min_ago.isoformat()},
            project_id=self.project.id,
        )
        assert event.group is not None
        group = event.group

        integration = self.create_integration(
            organization=org,
            provider="example",
            name="Example",
            external_id="example:1",
            oi_params={"config": {"project_issue_defaults": {group.project_id: {"project": "2"}}}},
        )
        create_path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/?action=create"
        link_path = f"/api/0/organizations/{org.slug}/issues/{group.id}/integrations/{integration.id}/?action=link"
        project_field = {
            "name": "project",
            "label": "Project",
            "choices": [("1", "Project 1"), ("2", "Project 2")],
            "type": "select",
            "default": "2",
        }
        with self.feature("organizations:integrations-issue-basic"):
            assert_default_project(create_path, "create", project_field)
            assert_default_project(link_path, "link", project_field)
