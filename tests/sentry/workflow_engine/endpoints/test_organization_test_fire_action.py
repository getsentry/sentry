from unittest import mock

import sentry_sdk

from sentry.integrations.jira.integration import JiraIntegration
from sentry.integrations.pagerduty.client import PagerDutyClient
from sentry.integrations.pagerduty.utils import PagerDutyServiceDict, add_service
from sentry.integrations.slack.utils.channel import SlackChannelIdData
from sentry.issues.action_log import ActionSource, GroupActionActor
from sentry.issues.action_log.types import CreateExternalIssueAction, CreateIssueAction
from sentry.models.project import Project
from sentry.notifications.notification_action.group_type_notification_registry import (
    IssueAlertRegistryHandler,
)
from sentry.notifications.notification_action.issue_alert_registry import (
    PagerDutyIssueAlertHandler,
)
from sentry.notifications.platform.types import NotificationProviderKey
from sentry.notifications.types import TEST_NOTIFICATION_ID
from sentry.shared_integrations.exceptions import IntegrationFormError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType
from tests.sentry.workflow_engine.test_base import BaseWorkflowTest

pytestmark = [requires_snuba]


class TestFireActionsEndpointTest(APITestCase, BaseWorkflowTest):
    endpoint = "sentry-api-0-organization-test-fire-actions"
    method = "POST"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.project = self.create_project(organization=self.organization)
        self.detector = self.create_detector(project=self.project)
        self.issue_stream_detector = self.create_detector(
            project=self.project, type=IssueStreamGroupType.slug
        )
        self.workflow = self.create_workflow()

    def setup_pd_service(self) -> PagerDutyServiceDict:
        service_info = {
            "type": "service",
            "integration_key": "PND123",
            "service_name": "Sentry Service",
        }
        _integration, org_integration = self.create_provider_integration_for(
            provider="pagerduty",
            name="Example PagerDuty",
            external_id="example-pd",
            metadata={"services": [service_info]},
            organization=self.organization,
            user=self.user,
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            return add_service(
                org_integration,
                service_name=service_info["service_name"],
                integration_key=service_info["integration_key"],
            )

    @mock.patch.object(PagerDutyClient, "send_trigger")
    @mock.patch(
        "sentry.notifications.notification_action.registry.group_type_notification_registry.get",
        return_value=IssueAlertRegistryHandler,
    )
    @mock.patch(
        "sentry.notifications.notification_action.registry.issue_alert_handler_registry.get",
        return_value=PagerDutyIssueAlertHandler,
    )
    def test_pagerduty_action(
        self,
        mock_get_issue_alert_handler: mock.MagicMock,
        mock_get_group_type_handler: mock.MagicMock,
        mock_send_trigger: mock.MagicMock,
    ) -> None:
        """Test a PagerDuty action"""
        service_info = self.setup_pd_service()

        action_data = [
            {
                "type": Action.Type.PAGERDUTY.value,
                "integration_id": service_info["integration_id"],
                "data": {
                    "priority": "info",
                },
                "config": {
                    "target_identifier": str(service_info["id"]),
                    "target_type": "specific",
                },
            }
        ]

        response = self.get_success_response(self.organization.slug, actions=action_data)
        assert response.status_code == 200
        assert mock_send_trigger.call_count == 1
        pagerduty_data = mock_send_trigger.call_args.kwargs.get("data")
        assert pagerduty_data is not None
        assert pagerduty_data["payload"]["summary"].startswith(
            f"[{self.issue_stream_detector.name}]:"
        )

    def test_plugin_action_rejected_as_deprecated(self) -> None:
        """Test that Plugin actions are rejected as deprecated"""
        action_data = [
            {
                "type": Action.Type.PLUGIN.value,
                "data": {},
                "config": {},
            }
        ]

        response = self.get_error_response(self.organization.slug, actions=action_data)
        assert response.status_code == 400

    @mock.patch.object(JiraIntegration, "create_issue")
    @mock.patch.object(sentry_sdk, "capture_exception")
    def test_action_with_integration_form_error(
        self, mock_sdk_capture: mock.MagicMock, mock_create_issue: mock.MagicMock
    ) -> None:
        """Test that integration form errors are returned correctly"""
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.jira_integration = self.create_provider_integration(
                provider="jira", name="Jira", external_id="jira:1"
            )
            self.jira_integration.add_organization(self.organization, self.user)

        form_errors = {"broken": "something went wrong"}
        mock_create_issue.side_effect = IntegrationFormError(form_errors)
        mock_sdk_capture.return_value = "abc-1234"

        action_data = [
            {
                "type": Action.Type.JIRA.value,
                "integration_id": self.jira_integration.id,
                "data": {
                    "dynamic_form_fields": [
                        {
                            "fake_field": "fake_value",
                        }
                    ],
                },
                "config": {"target_type": "specific"},
            }
        ]

        response = self.get_error_response(self.organization.slug, actions=action_data)

        assert response.status_code == 400
        assert response.data == {"actions": [str(form_errors)]}
        assert mock_create_issue.call_count == 1

    @mock.patch.object(JiraIntegration, "create_issue")
    @mock.patch.object(sentry_sdk, "capture_exception")
    def test_action_with_unexpected_error(
        self, mock_sdk_capture: mock.MagicMock, mock_create_issue: mock.MagicMock
    ) -> None:
        """Test that unexpected errors are handled correctly"""
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.jira_integration = self.create_provider_integration(
                provider="jira", name="Jira", external_id="jira:1"
            )
            self.jira_integration.add_organization(self.organization, self.user)

        mock_create_issue.side_effect = Exception("Something went wrong")
        mock_sdk_capture.return_value = "abc-1234"

        action_data = [
            {
                "type": Action.Type.JIRA.value,
                "integration_id": self.jira_integration.id,
                "data": {
                    "dynamic_form_fields": [
                        {
                            "fake_field": "fake_value",
                        }
                    ],
                },
                "config": {
                    "target_type": "specific",
                },
            }
        ]

        response = self.get_error_response(self.organization.slug, actions=action_data)
        assert response.status_code == 400
        assert mock_create_issue.call_count == 1
        assert response.data == {"actions": ["An unexpected error occurred. Error ID: 'abc-1234'"]}

    @mock.patch.object(JiraIntegration, "create_issue")
    def test_ticket_creation_attributes_to_request_user(
        self, mock_create_issue: mock.MagicMock
    ) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            jira_integration = self.create_provider_integration(
                provider="jira", name="Jira", external_id="jira:1"
            )
            jira_integration.add_organization(self.organization, self.user)

        mock_create_issue.return_value = {"key": "APP-123", "url": "https://example.com/APP-123"}

        action_data = [
            {
                "type": Action.Type.JIRA.value,
                "integration_id": jira_integration.id,
                "data": {},
                "config": {"target_type": "specific"},
            }
        ]

        actor = GroupActionActor.user(self.user.id)
        with capture_action_log() as log:
            self.get_success_response(self.organization.slug, actions=action_data)

        log.assert_logged(
            CreateIssueAction,
            source=ActionSource.WEB,
            actor=actor,
        )
        log.assert_logged(
            CreateExternalIssueAction,
            source=ActionSource.WEB,
            actor=actor,
        )

    def test_no_projects_available(self) -> None:
        """Test behavior when no projects are available for the organization"""
        Project.objects.filter(organization=self.organization).delete()

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        response = self.get_error_response(self.organization.slug, actions=action_data)
        assert response.status_code == 400
        assert response.data == {
            "detail": "No projects found for this organization that the user has access to"
        }

    @mock.patch("sentry.workflow_engine.endpoints.organization_test_fire_action.test_fire_actions")
    def test_uses_specified_project_slug(
        self,
        mock_test_fire_actions: mock.MagicMock,
    ) -> None:
        """Test that providing project_slug uses the specified project"""
        mock_test_fire_actions.return_value = (None, None)

        team = self.create_team(organization=self.organization, members=[self.user])
        target_project = self.create_project(
            organization=self.organization, name="zzz-target-project", teams=[team]
        )

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        response = self.get_success_response(
            self.organization.slug,
            actions=action_data,
            project_slug=target_project.slug,
        )
        assert response.status_code == 200

        # Verify test_fire_actions was called with the specified project
        mock_test_fire_actions.assert_called_once()
        _, project_arg = mock_test_fire_actions.call_args[0]
        assert project_arg == target_project

    @mock.patch("sentry.workflow_engine.endpoints.organization_test_fire_action.test_fire_actions")
    def test_member_without_alerts_write_denied(
        self,
        mock_test_fire_actions: mock.MagicMock,
    ) -> None:
        self.organization.update_option("sentry:alerts_member_write", False)
        member_user = self.create_user()
        self.create_member(user=member_user, organization=self.organization, teams=[self.team])
        self.login_as(member_user)

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        self.get_error_response(self.organization.slug, actions=action_data, status_code=403)
        mock_test_fire_actions.assert_not_called()

    @mock.patch("sentry.workflow_engine.endpoints.organization_test_fire_action.test_fire_actions")
    def test_member_with_alerts_write_allowed(
        self,
        mock_test_fire_actions: mock.MagicMock,
    ) -> None:
        mock_test_fire_actions.return_value = (None, None)
        self.organization.update_option("sentry:alerts_member_write", True)
        member_user = self.create_user()
        self.create_member(user=member_user, organization=self.organization, teams=[self.team])
        self.login_as(member_user)

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        self.get_success_response(self.organization.slug, actions=action_data)
        mock_test_fire_actions.assert_called_once()

    @mock.patch("sentry.workflow_engine.endpoints.organization_test_fire_action.test_fire_actions")
    def test_uses_project_where_member_has_alerts_write(
        self,
        mock_test_fire_actions: mock.MagicMock,
    ) -> None:
        mock_test_fire_actions.return_value = (None, None)
        self.organization.update_option("sentry:alerts_member_write", False)
        member_user = self.create_user()
        admin_team = self.create_team(organization=self.organization)
        admin_project = self.create_project(
            organization=self.organization, slug="zzz-admin-project", teams=[admin_team]
        )
        self.create_member(
            user=member_user,
            organization=self.organization,
            team_roles=[(self.team, "contributor"), (admin_team, "admin")],
        )
        self.login_as(member_user)

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        self.get_success_response(self.organization.slug, actions=action_data)
        _, project_arg = mock_test_fire_actions.call_args[0]
        assert project_arg == admin_project

    @mock.patch("sentry.workflow_engine.endpoints.organization_test_fire_action.test_fire_actions")
    def test_member_without_team_allowed_with_open_membership(
        self,
        mock_test_fire_actions: mock.MagicMock,
    ) -> None:
        mock_test_fire_actions.return_value = (None, None)
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.organization.update_option("sentry:alerts_member_write", True)
        member_user = self.create_user()
        self.create_member(user=member_user, organization=self.organization, teams=[])
        self.login_as(member_user)

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        self.get_success_response(
            self.organization.slug, actions=action_data, project_slug=self.project.slug
        )
        _, project_arg = mock_test_fire_actions.call_args[0]
        assert project_arg == self.project

    @mock.patch("sentry.workflow_engine.endpoints.organization_test_fire_action.test_fire_actions")
    def test_member_without_team_denied_with_closed_membership(
        self,
        mock_test_fire_actions: mock.MagicMock,
    ) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.organization.update_option("sentry:alerts_member_write", True)
        member_user = self.create_user()
        self.create_member(user=member_user, organization=self.organization, teams=[])
        self.login_as(member_user)

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        response = self.get_error_response(
            self.organization.slug,
            actions=action_data,
            project_slug=self.project.slug,
            status_code=400,
        )
        assert response.data == {
            "detail": "No projects found for this organization that the user has access to"
        }
        mock_test_fire_actions.assert_not_called()

    @mock.patch("sentry.workflow_engine.endpoints.organization_test_fire_action.test_fire_actions")
    def test_project_of_another_organization_denied(
        self,
        mock_test_fire_actions: mock.MagicMock,
    ) -> None:
        other_project = self.create_project(organization=self.create_organization())

        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        self.get_error_response(
            self.organization.slug,
            actions=action_data,
            project_slug=other_project.slug,
            status_code=400,
        )
        mock_test_fire_actions.assert_not_called()

    def test_invalid_project_slug(self) -> None:
        """Test that an invalid project_slug returns with a 400 error"""
        action_data = [
            {
                "type": Action.Type.EMAIL.value,
                "data": {},
                "config": {"target_type": "issue_owners"},
            }
        ]

        response = self.get_error_response(
            self.organization.slug,
            actions=action_data,
            project_slug="nonexistent-project",
        )
        assert response.status_code == 400

    def test_deprecated_plugin_returns_400(self) -> None:
        self.project.update_option("twilio:enabled", True)

        action_data = [
            {
                "type": Action.Type.WEBHOOK.value,
                "data": {},
                "config": {
                    "target_identifier": "twilio",
                    "target_type": None,
                },
            }
        ]

        response = self.get_error_response(self.organization.slug, actions=action_data)
        assert response.status_code == 400
        assert response.data == {
            "actions": {
                "service": ["Select a valid choice. twilio is not one of the available choices."]
            }
        }

    @mock.patch("sentry.notifications.notification_action.platform_dispatch.send_issue_alert")
    @mock.patch("sentry.integrations.slack.actions.form.get_channel_id")
    def test_updates_action_with_validated_data(
        self, mock_get_channel_id: mock.MagicMock, mock_send_issue_alert: mock.MagicMock
    ) -> None:
        self.integration, self.org_integration = self.create_provider_integration_for(
            provider="slack",
            organization=self.organization,
            user=self.user,
            name="slack",
            metadata={"domain_name": "https://slack.com"},
        )

        action_data = [
            {
                "type": Action.Type.SLACK,
                "config": {"targetDisplay": "cathy-sentry", "targetType": "specific"},
                "data": {"tags": "asdf"},
                "integrationId": self.integration.id,
            }
        ]

        mock_get_channel_id.return_value = SlackChannelIdData(
            prefix="#", channel_id="C1234567890", timed_out=False
        )

        self.get_success_response(self.organization.slug, actions=action_data)
        assert mock_send_issue_alert.call_count == 1
        invocation, provider = mock_send_issue_alert.call_args.args
        assert invocation.action.id == TEST_NOTIFICATION_ID
        assert invocation.action.config["target_identifier"] == "C1234567890"
        assert provider == NotificationProviderKey.SLACK
