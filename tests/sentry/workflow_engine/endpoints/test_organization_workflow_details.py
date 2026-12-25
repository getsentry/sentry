from contextlib import AbstractContextManager
from unittest import mock

import responses
from django.test import override_settings
from rest_framework.test import APIClient

from sentry import audit_log
from sentry.api.serializers import serialize
from sentry.auth.access import SystemAccess
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.deletions.tasks.scheduled import run_scheduled_deletions
from sentry.incidents.grouptype import MetricIssue
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.rule import Rule
from sentry.seer import agent_token
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import TaskRunner
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.workflow_engine.defaults.detectors import ensure_default_all_projects_detector
from sentry.workflow_engine.endpoints.validators.base.workflow import WorkflowValidator
from sentry.workflow_engine.models import (
    Action,
    AlertRuleWorkflow,
    Condition,
    DataCondition,
    DataConditionGroup,
    DataConditionGroupAction,
    Workflow,
    WorkflowDataConditionGroup,
)
from sentry.workflow_engine.models.detector_workflow import DetectorWorkflow
from sentry.workflow_engine.registry import condition_handler_registry
from sentry.workflow_engine.types import WorkflowEngineAPIOperation, WorkflowSettings, WorkflowType
from sentry.workflow_engine.typings.notification_action import ActionTarget, ActionType
from tests.sentry.workflow_engine.endpoints.test_helpers import (
    GET_AND_PUT_ONLY_AVAILABILITY,
    override_workflow_api_availability,
)
from tests.sentry.workflow_engine.test_base import (
    BaseWorkflowTest,
    MockActionValidatorTranslator,
    ProjectAccessTestMixin,
)

AGENT_TOKEN_SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"


class OrganizationWorkflowDetailsBaseTest(APITestCase):
    endpoint = "sentry-api-0-organization-workflow-details"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)


@cell_silo_test
class OrganizationWorkflowIndexGetTest(OrganizationWorkflowDetailsBaseTest):
    def test_simple(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)
        response = self.get_success_response(self.organization.slug, workflow.id)
        assert response.data == serialize(workflow)

    def test_does_not_exist(self) -> None:
        self.get_error_response(self.organization.slug, 3, status_code=404)

    def test_pending_deletion(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)
        workflow.status = ObjectStatus.PENDING_DELETION
        workflow.save()
        self.get_error_response(self.organization.slug, workflow.id, status_code=404)

    def test_type_closed_for_get_is_not_found(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, type=WorkflowType.INBOX
        )

        with override_workflow_api_availability(
            WorkflowType.INBOX,
            {**WorkflowSettings.DEFAULT_API_AVAILABILITY, WorkflowEngineAPIOperation.GET: False},
        ):
            self.get_error_response(self.organization.slug, inbox_workflow.id, status_code=404)

    def test_type_open_for_get_is_returned(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, type=WorkflowType.INBOX
        )

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            response = self.get_success_response(self.organization.slug, inbox_workflow.id)

        assert response.data == serialize(inbox_workflow)

    def test_all_projects_workflow(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)
        detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=workflow, detector=detector)

        response = self.get_success_response(self.organization.slug, workflow.id)

        assert response.data["id"] == str(workflow.id)


@cell_silo_test
class OrganizationWorkflowProjectScopeTest(APITestCase):
    endpoint = "sentry-api-0-organization-workflow-project-scope"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def test_project_scope(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)
        other_project = self.create_project(organization=self.organization)
        for _ in range(2):
            detector = self.create_detector(project=self.project, type=MetricIssue.slug)
            self.create_detector_workflow(workflow=workflow, detector=detector)
        other_detector = self.create_detector(project=other_project)
        self.create_detector_workflow(workflow=workflow, detector=other_detector)

        response = self.get_success_response(self.organization.slug, workflow.id)

        assert response.data == {
            "projectIds": [
                str(project_id) for project_id in sorted([self.project.id, other_project.id])
            ],
            "includesAllProjects": False,
        }

    def test_unattached_workflow(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)

        response = self.get_success_response(self.organization.slug, workflow.id)

        assert response.data == {
            "projectIds": [],
            "includesAllProjects": False,
        }

    def test_workflow_in_another_organization_is_not_found(self) -> None:
        other_organization = self.create_organization()
        workflow = self.create_workflow(organization_id=other_organization.id)

        self.get_error_response(self.organization.slug, workflow.id, status_code=404)

    def test_all_projects_workflow(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)
        detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=workflow, detector=detector)

        response = self.get_success_response(self.organization.slug, workflow.id)

        assert response.data == {
            "projectIds": [],
            "includesAllProjects": True,
        }

    def test_only_get_is_supported(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)

        self.get_error_response(self.organization.slug, workflow.id, method="post", status_code=405)


@cell_silo_test
class OrganizationUpdateWorkflowTest(OrganizationWorkflowDetailsBaseTest, BaseWorkflowTest):
    method = "PUT"

    def test_update_cannot_replace_internal_condition(self) -> None:
        condition = self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
        )
        handler = condition_handler_registry.get(Condition.FIRST_SEEN_EVENT)
        with mock.patch.object(handler, "is_internal", True):
            response = self.get_error_response(
                self.organization.slug,
                self.workflow.id,
                status_code=400,
                raw_data={
                    **self.valid_workflow,
                    "triggers": {
                        "logicType": "any",
                        "conditions": [
                            {
                                "id": condition.id,
                                "type": Condition.REAPPEARED_EVENT,
                                "comparison": True,
                                "conditionResult": True,
                            }
                        ],
                    },
                },
            )
        assert "Internal condition groups" in str(response.data)
        condition.refresh_from_db()
        assert condition.type == Condition.FIRST_SEEN_EVENT

    def test_update_cannot_clear_internal_conditions(self) -> None:
        condition = self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
        )
        handler = condition_handler_registry.get(Condition.FIRST_SEEN_EVENT)
        with mock.patch.object(handler, "is_internal", True):
            response = self.get_error_response(
                self.organization.slug,
                self.workflow.id,
                status_code=400,
                raw_data={
                    **self.valid_workflow,
                    "triggers": {"logicType": "any", "conditions": []},
                },
            )
        assert "Internal condition groups" in str(response.data)
        condition.refresh_from_db()
        assert condition.type == Condition.FIRST_SEEN_EVENT

    def test_update_cannot_remove_internal_action_filter(self) -> None:
        group = self.create_data_condition_group(organization=self.organization)
        self.create_data_condition(
            condition_group=group, type=Condition.ISSUE_OCCURRENCES, comparison={"value": 1}
        )
        link = self.create_workflow_data_condition_group(
            workflow=self.workflow, condition_group=group
        )
        handler = condition_handler_registry.get(Condition.ISSUE_OCCURRENCES)
        with mock.patch.object(handler, "is_internal", True):
            response = self.get_error_response(
                self.organization.slug,
                self.workflow.id,
                status_code=400,
                raw_data={**self.valid_workflow, "actionFilters": []},
            )
        assert "Internal condition groups" in str(response.data)
        assert self.workflow.workflowdataconditiongroup_set.filter(id=link.id).exists()

    def setUp(self) -> None:
        super().setUp()
        self.valid_workflow = {
            "name": "Test Workflow",
            "enabled": True,
            "config": {},
            "triggers": {"logicType": "any", "conditions": []},
            "actionFilters": [],
        }
        validator = WorkflowValidator(
            data=self.valid_workflow,
            context={
                "organization": self.organization,
                "request": self.make_request(),
                "access": SystemAccess(),
            },
        )
        validator.is_valid(raise_exception=True)
        self.workflow = validator.create(validator.validated_data)

        self.sentry_app, self.sentry_app_installation = self.create_sentry_app_with_schema()
        self.sentry_app_settings = [
            {"name": "alert_prefix", "value": "[Not Good]"},
            {"name": "channel", "value": "#ignored-errors"},
            {"name": "best_emoji", "value": ":fire:"},
            {"name": "teamId", "value": "1"},
            {"name": "assigneeId", "value": "3"},
        ]

    def test_type_open_for_put_is_updated(self) -> None:
        self.workflow.update(type=WorkflowType.INBOX, config={"frequency": 10})

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            self.get_success_response(
                self.organization.slug,
                self.workflow.id,
                raw_data={"name": "Updated Workflow"},
            )

        self.workflow.refresh_from_db()

        assert self.workflow.name == "Updated Workflow"
        assert self.workflow.config == {"frequency": 10}
        assert self.workflow.type == WorkflowType.INBOX

    def test_config_update_preserves_managed_workflow_identity(self) -> None:
        self.workflow.update(type=WorkflowType.INBOX, config={"default_key": "inbox_default"})

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            self.get_success_response(
                self.organization.slug,
                self.workflow.id,
                raw_data={"name": "Updated Workflow", "config": {"frequency": 10}},
            )

        self.workflow.refresh_from_db()
        assert self.workflow.config == {"frequency": 10, "default_key": "inbox_default"}

    def test_type_closed_for_put_is_not_found(self) -> None:
        with override_workflow_api_availability(
            WorkflowType.ALERT,
            {**WorkflowSettings.DEFAULT_API_AVAILABILITY, WorkflowEngineAPIOperation.PUT: False},
        ):
            self.get_error_response(
                self.organization.slug,
                self.workflow.id,
                raw_data={**self.valid_workflow, "name": "Updated Workflow"},
                status_code=404,
            )

        self.workflow.refresh_from_db()

        assert self.workflow.name == "Test Workflow"

    def test_update_accepts_matching_type(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={**self.valid_workflow, "name": "Updated Workflow", "type": "alert"},
        )

        assert response.data["type"] == "alert"

        self.workflow.refresh_from_db()

        assert self.workflow.name == "Updated Workflow"

    def test_type_open_for_put_rejects_a_different_type(self) -> None:
        self.workflow.update(type=WorkflowType.INBOX)

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            response = self.get_error_response(
                self.organization.slug,
                self.workflow.id,
                raw_data={**self.valid_workflow, "name": "Updated Workflow", "type": "alert"},
                status_code=400,
            )

        assert response.data == {"type": ["Workflow type cannot be changed"]}

        self.workflow.refresh_from_db()

        assert self.workflow.name == "Test Workflow"

        assert self.workflow.type == WorkflowType.INBOX

    def test_team_admin_can_update_project_scoped_workflow(self) -> None:
        detector = self.create_detector(project=self.project)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        team_admin = self.create_user()
        self.create_member(
            team_roles=[(self.team, "admin")],
            user=team_admin,
            role="member",
            organization=self.organization,
        )
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(team_admin)

        self.get_success_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={**self.valid_workflow, "name": "Updated Workflow"},
        )

        self.workflow.refresh_from_db()
        assert self.workflow.name == "Updated Workflow"

    def test_team_contributor_cannot_update_project_scoped_workflow(self) -> None:
        detector = self.create_detector(project=self.project)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        team_contributor = self.create_user()
        self.create_member(
            team_roles=[(self.team, "contributor")],
            user=team_contributor,
            role="member",
            organization=self.organization,
        )
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(team_contributor)

        self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={**self.valid_workflow, "name": "Unauthorized update"},
            status_code=403,
        )

        self.workflow.refresh_from_db()
        assert self.workflow.name != "Unauthorized update"

    def test_team_admin_cannot_update_detached_workflow(self) -> None:
        team_admin = self.create_user()
        self.create_member(
            team_roles=[(self.team, "admin")],
            user=team_admin,
            role="member",
            organization=self.organization,
        )
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(team_admin)

        self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={**self.valid_workflow, "name": "Unauthorized update"},
            status_code=403,
        )

        self.workflow.refresh_from_db()
        assert self.workflow.name != "Unauthorized update"

    def test_team_admin_cannot_update_workflow_with_mixed_project_access(self) -> None:
        accessible_detector = self.create_detector(project=self.project)
        other_team = self.create_team(organization=self.organization)
        other_project = self.create_project(
            organization=self.organization,
            teams=[other_team],
        )
        inaccessible_detector = self.create_detector(project=other_project)
        self.create_detector_workflow(workflow=self.workflow, detector=accessible_detector)
        self.create_detector_workflow(workflow=self.workflow, detector=inaccessible_detector)
        team_admin = self.create_user()
        self.create_member(
            team_roles=[(self.team, "admin")],
            user=team_admin,
            role="member",
            organization=self.organization,
        )
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(team_admin)

        self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={**self.valid_workflow, "name": "Unauthorized update"},
            status_code=403,
        )

        self.workflow.refresh_from_db()
        assert self.workflow.name != "Unauthorized update"

    def test_simple(self) -> None:
        self.valid_workflow["name"] = "Updated Workflow"
        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        updated_workflow = Workflow.objects.get(id=response.data.get("id"))

        assert response.status_code == 200
        assert updated_workflow.name == "Updated Workflow"

    def test_update_ignores_id_in_payload(self) -> None:
        original_id = self.workflow.id
        unused_id = original_id + 1000

        response = self.get_success_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={**self.valid_workflow, "id": str(unused_id), "name": "Updated Workflow"},
        )

        assert response.data["id"] == str(original_id)
        assert Workflow.objects.get(id=original_id).name == "Updated Workflow"
        assert not Workflow.objects.filter(id=unused_id).exists()

    def test_update_rejects_non_object_actions(self) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [],
                "actions": [None],
            }
        ]

        self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=self.valid_workflow,
            status_code=400,
        )

    def test_all_projects_workflow_requires_org_write(self) -> None:
        detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        self.organization.update_option("sentry:alerts_member_write", True)
        self.login_as(member)

        self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={**self.valid_workflow, "name": "Unauthorized update"},
            status_code=403,
        )

        self.workflow.refresh_from_db()
        assert self.workflow.name != "Unauthorized update"

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_all_projects_workflow_agent_token_advertises_org_write(self) -> None:
        detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["org:read"],
            session_id="workflow-update",
        )
        client = APIClient()

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/{self.workflow.id}/",
                data={**self.valid_workflow, "name": "Unauthorized update"},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token}",
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="org:write"'
        )

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_project_scoped_workflow_agent_token_advertises_alerts_write(self) -> None:
        detector = self.create_detector(project=self.project)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        workflow_data = {**self.valid_workflow, "name": "Approved update"}
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["org:read"],
            session_id="workflow-update",
        )
        client = APIClient()

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/{self.workflow.id}/",
                data=workflow_data,
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token}",
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"]
            == 'Bearer error="insufficient_scope", scope="alerts:write"'
        )
        self.workflow.refresh_from_db()
        assert self.workflow.name != "Approved update"

        retry_token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["alerts:write"],
            session_id="workflow-update",
        )
        with self.feature(agent_token.FEATURE_FLAG):
            retry_response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/{self.workflow.id}/",
                data=workflow_data,
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {retry_token}",
            )

        assert retry_response.status_code == 200, retry_response.content
        self.workflow.refresh_from_db()
        assert self.workflow.name == "Approved update"

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_all_projects_workflow_agent_token_does_not_advertise_ungrantable_scope(self) -> None:
        detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        user = self.create_user()
        self.create_member(
            user=user, organization=self.organization, role="member", teams=[self.team]
        )
        token, _ = agent_token.encode_agent_token(
            user_id=user.id,
            organization_id=self.organization.id,
            scopes=["org:read"],
            session_id="workflow-update",
        )
        client = APIClient()

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/{self.workflow.id}/",
                data={**self.valid_workflow, "name": "Unauthorized update"},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token}",
            )

        assert response.status_code == 403, response.content
        assert "insufficient_scope" not in response.get("WWW-Authenticate", "")

    def test_update_action_filter_with_string_encoded_id(self) -> None:
        dcg = DataConditionGroup.objects.create(
            organization=self.organization,
            logic_type=DataConditionGroup.Type.ANY,
        )
        WorkflowDataConditionGroup.objects.create(
            condition_group=dcg,
            workflow=self.workflow,
        )

        data = {
            **self.valid_workflow,
            "actionFilters": [
                {
                    "id": str(dcg.id),
                    "logicType": "all",
                    "conditions": [],
                    "actions": [],
                }
            ],
        }

        self.get_success_response(self.organization.slug, self.workflow.id, raw_data=data)

        dcg.refresh_from_db()
        assert dcg.logic_type == DataConditionGroup.Type.ALL

    def test_update__assigned_to_foreign_team(self) -> None:
        other_org = self.create_organization()
        other_team = self.create_team(organization=other_org)
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [
                    {
                        "type": Condition.ASSIGNED_TO.value,
                        "comparison": {"targetType": "Team", "targetIdentifier": other_team.id},
                        "conditionResult": True,
                    }
                ],
                "actions": [],
            }
        ]

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=self.valid_workflow,
            status_code=400,
        )
        assert "not part of the organization" in str(response.data).lower()

    def test_update__assigned_to_in_org(self) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [
                    {
                        "type": Condition.ASSIGNED_TO.value,
                        "comparison": {"targetType": "Team", "targetIdentifier": self.team.id},
                        "conditionResult": True,
                    }
                ],
                "actions": [],
            }
        ]

        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        assert response.status_code == 200

    def test_update_owner(self) -> None:
        assert self.workflow.owner_team_id is None
        assert self.workflow.owner_user_id is None

        # update owner to user
        self.valid_workflow["owner"] = f"user:{self.user.id}"
        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        updated_workflow = Workflow.objects.get(id=response.data.get("id"))
        assert response.status_code == 200
        assert response.data == serialize(updated_workflow)
        assert response.data["owner"] == f"user:{self.user.id}"
        assert updated_workflow.owner_user_id == self.user.id

        # update owner to team
        self.valid_workflow["owner"] = f"team:{self.team.id}"
        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        updated_workflow = Workflow.objects.get(id=response.data.get("id"))
        assert response.status_code == 200
        assert response.data == serialize(updated_workflow)
        assert response.data["owner"] == f"team:{self.team.id}"
        assert updated_workflow.owner_team_id == self.team.id

    def test_update_add_environment(self) -> None:
        assert self.workflow.environment is None

        self.valid_workflow["environment"] = self.environment.name
        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        updated_workflow = Workflow.objects.get(id=response.data.get("id"))

        assert response.status_code == 200
        assert response.data["environment"] == self.environment.name
        assert updated_workflow.environment_id == self.environment.id

    def test_update_environment(self) -> None:
        self.workflow.environment_id = self.environment.id
        self.workflow.save()
        self.workflow.refresh_from_db()
        assert self.workflow.environment_id == self.environment.id

        test_environment = self.create_environment(name="test", project=self.project)
        self.valid_workflow["environment"] = test_environment.name
        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        updated_workflow = Workflow.objects.get(id=response.data.get("id"))

        assert response.status_code == 200
        assert response.data["environment"] == test_environment.name
        assert updated_workflow.environment_id == test_environment.id

    def test_update_rejects_object_condition_result_on_existing_condition(self) -> None:
        condition = self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVERY_EVENT,
            comparison=True,
            condition_result=True,
        )
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [
                {
                    "id": condition.id,
                    "type": Condition.EVERY_EVENT.value,
                    "comparison": True,
                    "conditionResult": {},
                }
            ],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=self.valid_workflow,
            status_code=400,
        )

        assert "must be a boolean" in str(response.data)
        condition.refresh_from_db()
        assert condition.condition_result is True

    def _create_frequency_trigger(self) -> DataCondition:
        return self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1h", "value": 10},
            condition_result=True,
        )

    def _assert_invalid_triggers(self, conditions: list[dict[str, object]]) -> None:
        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data={
                **self.valid_workflow,
                "triggers": {"logicType": "any-short", "conditions": conditions},
            },
            status_code=400,
        )
        assert response.data["code"] == "invalid_trigger_condition"

    def test_update_legacy_frequency_trigger(self) -> None:
        self.create_alert_rule_workflow(workflow=self.workflow, rule_id=1)
        self._create_frequency_trigger()
        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
            condition_result=True,
        )
        # The editor strips condition IDs, even when only the threshold changes.
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [
                {"type": "first_seen_event", "comparison": True},
                {"type": "event_frequency_count", "comparison": {"interval": "1h", "value": 20}},
            ],
        }
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "all",
                "conditions": [{"type": "latest_release", "comparison": True}],
                "actions": [],
            }
        ]
        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        # API clients can also submit the saved definition with IDs intact.
        saved = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=response.data
        )
        triggers = saved.data["triggers"]
        assert triggers["logicType"] == "any-short"
        assert {c["type"]: c["comparison"] for c in triggers["conditions"]} == {
            "first_seen_event": True,
            "event_frequency_count": {"interval": "1h", "value": 20},
        }
        assert [c["type"] for c in saved.data["actionFilters"][0]["conditions"]] == [
            "latest_release"
        ]

    def test_frequency_trigger_requires_legacy_issue_alert(self) -> None:
        frequency = serialize(self._create_frequency_trigger())
        self._assert_invalid_triggers([frequency])
        self.create_alert_rule_workflow(workflow=self.workflow, alert_rule_id=1)
        self._assert_invalid_triggers([frequency])

    def test_legacy_frequency_triggers_cannot_expand_or_be_restored(self) -> None:
        self.create_alert_rule_workflow(workflow=self.workflow, rule_id=1)
        self.create_alert_rule_workflow(workflow=self.workflow, rule_id=2)
        trigger = self._create_frequency_trigger()
        frequency: dict[str, object] = {"type": trigger.type, "comparison": trigger.comparison}
        self._assert_invalid_triggers([frequency, frequency])
        self._assert_invalid_triggers([{**frequency, "type": "event_unique_user_frequency_count"}])
        self._assert_invalid_triggers([{"type": "latest_release", "comparison": True}])

        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [{"type": "every_event", "comparison": True}],
        }
        self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        self._assert_invalid_triggers([frequency])

    def test_update_rejects_operator_condition_in_triggers(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [
                {
                    "type": Condition.GREATER.value,
                    "comparison": 0,
                    "conditionResult": 75,
                }
            ],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=self.valid_workflow,
            status_code=400,
        )
        assert "is not a valid workflow_trigger condition" in str(response.data)
        assert response.data["code"] == "invalid_trigger_condition"
        assert self.workflow.when_condition_group is not None
        assert not self.workflow.when_condition_group.conditions.filter(
            type=Condition.GREATER
        ).exists()

    def test_update_keeps_migrated_frequency_condition_in_triggers(self) -> None:
        # Alerts migrated to Monitors & Alerts can carry a frequency condition in
        # the trigger group. Re-saving such an alert unchanged must not fail
        # handler-group validation on a condition the user did not add.
        condition = self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1h", "value": 10},
        )
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [
                {
                    "id": condition.id,
                    "type": Condition.EVENT_FREQUENCY_COUNT.value,
                    "comparison": {"interval": "1h", "value": 10},
                    "conditionResult": True,
                }
            ],
        }

        self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        when_group = self.workflow.when_condition_group
        assert when_group is not None
        assert when_group.conditions.filter(id=condition.id).exists()

    def test_update_rejects_new_frequency_condition_in_triggers(self) -> None:
        # Grandfathering covers the migrated condition only; adding another
        # frequency condition to the triggers is still rejected.
        condition = self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1h", "value": 10},
        )
        frequency = {
            "type": Condition.EVENT_FREQUENCY_COUNT.value,
            "comparison": {"interval": "1h", "value": 10},
            "conditionResult": True,
        }
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [{"id": condition.id, **frequency}, frequency],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=self.valid_workflow,
            status_code=400,
        )
        assert "is not a valid workflow_trigger condition" in str(response.data)

    @responses.activate
    def test_update_add_sentry_app_action(self) -> None:
        """
        Test that adding a sentry app action to a workflow works as expected
        """
        responses.add(
            method=responses.POST,
            url="https://example.com/sentry/alert-rule",
            status=200,
        )
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [
                    {
                        "type": Condition.ISSUE_OCCURRENCES.value,
                        "comparison": {"value": 1},
                        "conditionResult": True,
                    }
                ],
                "actions": [
                    {
                        "config": {
                            "targetIdentifier": str(self.sentry_app.id),
                            "targetType": ActionType.SENTRY_APP,
                        },
                        "data": {"settings": self.sentry_app_settings},
                        "type": Action.Type.SENTRY_APP,
                    },
                ],
            }
        ]
        response = self.get_success_response(
            self.organization.slug, self.workflow.id, raw_data=self.valid_workflow
        )
        updated_workflow = Workflow.objects.get(id=response.data.get("id"))
        action_filter = WorkflowDataConditionGroup.objects.get(workflow=updated_workflow)
        dcga = DataConditionGroupAction.objects.get(condition_group=action_filter.condition_group)
        action = dcga.action

        assert response.status_code == 200
        assert action.type == Action.Type.SENTRY_APP
        assert action.config == {
            "target_identifier": str(self.sentry_app.id),
            "target_type": ActionTarget.SENTRY_APP.value,
        }
        assert action.data["settings"] == self.sentry_app_settings

    def test_update_rejects_non_numeric_sentry_app_target_identifier(self) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [],
                "actions": [
                    {
                        "config": {
                            "targetIdentifier": str(self.sentry_app_installation.uuid),
                            "targetType": ActionType.SENTRY_APP,
                        },
                        "data": {"settings": self.sentry_app_settings},
                        "type": Action.Type.SENTRY_APP,
                    },
                ],
            }
        ]

        self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=self.valid_workflow,
            status_code=400,
        )

    def test_update_triggers_with_empty_conditions(self) -> None:
        """Test that passing an empty list to triggers.conditions clears all conditions"""
        # Create a workflow with a trigger condition
        workflow_with_conditions = {
            "name": "Workflow with Conditions",
            "enabled": True,
            "config": {},
            "triggers": {
                "logicType": "any-short",
                "conditions": [
                    {"type": "first_seen_event", "comparison": True, "conditionResult": True},
                ],
            },
            "action_filters": [],
        }

        validator = WorkflowValidator(
            data=workflow_with_conditions,
            context={
                "organization": self.organization,
                "request": self.make_request(),
                "access": SystemAccess(),
            },
        )
        validator.is_valid(raise_exception=True)
        workflow = validator.create(validator.validated_data)

        # Verify the condition was created
        assert workflow.when_condition_group is not None
        assert workflow.when_condition_group.conditions.count() == 1

        # Now update with empty conditions list
        data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any",
                "conditions": [],
            },
        }

        response = self.get_success_response(self.organization.slug, workflow.id, raw_data=data)

        assert response.status_code == 200

        # Verify all conditions were removed
        workflow.refresh_from_db()
        assert workflow.when_condition_group is not None
        assert workflow.when_condition_group.conditions.count() == 0

    def test_update_triggers_when_workflow_has_no_when_condition_group(self) -> None:
        """Test that updating triggers on a workflow without a when_condition_group connects
        the newly created condition group to the workflow"""
        workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=None,
        )

        initial_when_condition_group = workflow.when_condition_group
        assert initial_when_condition_group is None

        data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any-short",
                "conditions": [
                    {"type": "every_event", "comparison": True, "conditionResult": True},
                ],
            },
        }

        response = self.get_success_response(self.organization.slug, workflow.id, raw_data=data)

        assert response.status_code == 200
        assert response.data["triggers"] is not None
        assert response.data["triggers"]["logicType"] == "any-short"
        assert len(response.data["triggers"]["conditions"]) == 1
        assert response.data["triggers"]["conditions"][0]["type"] == "every_event"

        workflow.refresh_from_db()

        when_condition_group = workflow.when_condition_group
        assert when_condition_group is not None
        assert when_condition_group.logic_type == DataConditionGroup.Type.ANY_SHORT_CIRCUIT
        assert when_condition_group.organization_id == self.organization.id
        assert when_condition_group.conditions.count() == 1

    def test_update_detectors_add_detector(self) -> None:
        detector1 = self.create_detector(project=self.project)
        detector2 = self.create_detector(project=self.project, type=MetricIssue.slug)

        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 0

        data = {
            **self.valid_workflow,
            "detectorIds": [detector1.id, detector2.id],
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.workflow.id,
                raw_data=data,
            )

        assert response.status_code == 200

        detector_workflows = DetectorWorkflow.objects.filter(workflow=self.workflow)
        assert detector_workflows.count() == 2
        detector_ids = {dw.detector_id for dw in detector_workflows}
        assert detector_ids == {detector1.id, detector2.id}

        with assume_test_silo_mode(SiloMode.CONTROL):
            audit_entries = AuditLogEntry.objects.filter(
                event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                actor=self.user,
            )
            assert audit_entries.count() == 2
            assert {entry.target_object for entry in audit_entries} == {
                dw.id for dw in detector_workflows
            }

    def test_update_detectors_replace_detectors(self) -> None:
        """Test replacing existing detectors with new ones"""
        existing_detector = self.create_detector(project=self.project)
        new_detector = self.create_detector(project=self.project, type=MetricIssue.slug)

        existing_detector_workflow = DetectorWorkflow.objects.create(
            detector=existing_detector, workflow=self.workflow
        )
        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 1

        data = {
            **self.valid_workflow,
            "detectorIds": [new_detector.id],
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.workflow.id,
                raw_data=data,
            )

        assert response.status_code == 200

        # Verify old detector was removed and new one added
        detector_workflows = DetectorWorkflow.objects.filter(workflow=self.workflow)
        assert detector_workflows.count() == 1
        detector_workflow = detector_workflows.first()
        assert detector_workflow is not None
        assert detector_workflow.detector_id == new_detector.id

        # Verify audit log entries for both adding new detector and removing old detector
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                    actor=self.user,
                    target_object=detector_workflow.id,
                ).count()
                == 1
            )

            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                    target_object=existing_detector_workflow.id,
                ).count()
                == 1
            )

    def test_update_detectors_remove_all_detectors(self) -> None:
        """Test removing all detectors by passing empty list"""
        # Create and connect a detector initially
        detector = self.create_detector(project=self.project)
        detector_workflow = DetectorWorkflow.objects.create(
            detector=detector, workflow=self.workflow
        )
        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 1

        data = {
            **self.valid_workflow,
            "detectorIds": [],
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.workflow.id,
                raw_data=data,
            )

        assert response.status_code == 200

        # Verify all detectors were removed
        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 0

        # Verify audit log entry for removing detector
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                    target_object=detector_workflow.id,
                ).count()
                == 1
            )

    def test_update_detectors_invalid_detector_ids(self) -> None:
        """Test validation failure with non-existent detector IDs"""
        data = {
            **self.valid_workflow,
            "detectorIds": [999999],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
            status_code=400,
        )

        assert "Some detectors do not exist" in str(response.data)

    def test_update_detectors_from_different_organization(self) -> None:
        """Test validation failure when detectors belong to different organization"""
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        other_detector = self.create_detector(project=other_project)

        data = {
            **self.valid_workflow,
            "detectorIds": [other_detector.id],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
            status_code=400,
        )

        assert "Some detectors do not exist" in str(response.data)

    def test_update_detectors_permission_denied_cross_project_idor(self) -> None:
        """
        Test that a user cannot connect a detector from a project they don't have access to.
        This is a regression test for an IDOR vulnerability where users with alerts:write scope
        in one project could manipulate detector-workflow connections for detectors in other
        projects they don't have access to.
        """
        # Disable Open Membership - this is the key condition
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        # Create two teams: one for Alice, one for Bob
        team_alice = self.create_team(organization=self.organization, name="team-alice")
        team_bob = self.create_team(organization=self.organization, name="team-bob")

        # Create two projects, each owned by a different team
        self.create_project(organization=self.organization, teams=[team_alice], name="proj-alice")
        project_bob = self.create_project(
            organization=self.organization, teams=[team_bob], name="proj-bob"
        )

        # Create user Alice - member of team_alice only (has access to project_alice)
        alice = self.create_user(is_superuser=False)
        self.create_member(
            user=alice,
            organization=self.organization,
            role="member",
            teams=[team_alice],
        )

        # Create a detector in Bob's project (Alice should NOT have access to this)
        bob_detector = self.create_detector(project=project_bob, name="Bob's Detector")

        # Create Alice's workflow
        alice_workflow = self.create_workflow(organization_id=self.organization.id)

        # Login as Alice
        self.login_as(alice)

        # Alice attempts to connect Bob's detector to her workflow
        # This should fail because Alice doesn't have access to project_bob
        data = {
            **self.valid_workflow,
            "detectorIds": [bob_detector.id],
        }

        self.get_error_response(
            self.organization.slug,
            alice_workflow.id,
            raw_data=data,
            status_code=403,  # Should be permission denied
        )

        # Verify the detector-workflow connection was NOT created
        assert (
            DetectorWorkflow.objects.filter(workflow=alice_workflow, detector=bob_detector).count()
            == 0
        )

    def test_update_detectors_permission_allowed_when_user_has_project_access(self) -> None:
        """
        Test that a user CAN connect a detector from a project they have access to.
        Companion test to test_update_detectors_permission_denied_cross_project_idor.
        """
        # Disable Open Membership
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        # Create a team and project for the user
        user_team = self.create_team(organization=self.organization, name="user-team")
        user_project = self.create_project(
            organization=self.organization, teams=[user_team], name="user-proj"
        )

        # Create user with team access
        user_with_access = self.create_user(is_superuser=False)
        self.create_member(
            user=user_with_access,
            organization=self.organization,
            role="member",
            teams=[user_team],
        )

        # Create a detector in the user's project
        user_detector = self.create_detector(project=user_project, name="User's Detector")

        # Create the user's workflow
        user_workflow = self.create_workflow(organization_id=self.organization.id)

        # Login as the user
        self.login_as(user_with_access)

        # User connects their own detector - this SHOULD succeed
        data = {
            **self.valid_workflow,
            "detectorIds": [user_detector.id],
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                user_workflow.id,
                raw_data=data,
            )

        assert response.status_code == 200

        # Verify the detector-workflow connection WAS created
        assert (
            DetectorWorkflow.objects.filter(workflow=user_workflow, detector=user_detector).count()
            == 1
        )

    def test_update_detectors_transaction_rollback_on_validation_failure(self) -> None:
        """Test that workflow updates are rolled back when detector validation fails"""
        existing_detector = self.create_detector(project=self.project)
        DetectorWorkflow.objects.create(detector=existing_detector, workflow=self.workflow)

        initial_workflow_name = self.workflow.name
        initial_detector_count = DetectorWorkflow.objects.filter(workflow=self.workflow).count()

        data = {
            **self.valid_workflow,
            "name": "Should Not Be Updated",
            "detectorIds": [999999],
        }

        with outbox_runner():
            response = self.get_error_response(
                self.organization.slug,
                self.workflow.id,
                raw_data=data,
                status_code=400,
            )

        self.workflow.refresh_from_db()
        assert self.workflow.name == initial_workflow_name
        assert (
            DetectorWorkflow.objects.filter(workflow=self.workflow).count()
            == initial_detector_count
        )
        assert "Some detectors do not exist" in str(response.data)

        # Verify no detector-related audit entries were created
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                    actor=self.user,
                ).count()
                == 0
            )
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                ).count()
                == 0
            )

    def test_update_without_detector_ids(self) -> None:
        """Test that omitting detectorIds doesn't affect existing detector connections"""
        detector = self.create_detector(project=self.project)
        DetectorWorkflow.objects.create(detector=detector, workflow=self.workflow)
        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 1

        data = {
            **self.valid_workflow,
            "name": "Updated Without Detectors",
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.workflow.id,
                raw_data=data,
            )

        assert response.status_code == 200

        self.workflow.refresh_from_db()
        assert self.workflow.name == "Updated Without Detectors"
        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 1

    def test_update_detectors_no_changes(self) -> None:
        """Test that passing the same detector IDs doesn't change anything"""
        detector = self.create_detector(project=self.project)
        DetectorWorkflow.objects.create(detector=detector, workflow=self.workflow)
        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 1

        data = {
            **self.valid_workflow,
            "detectorIds": [detector.id],  # Same detector ID that's already connected
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.workflow.id,
                raw_data=data,
            )

        assert response.status_code == 200
        assert DetectorWorkflow.objects.filter(workflow=self.workflow).count() == 1

        # Verify no detector-related audit entries were created since no changes were made
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                    actor=self.user,
                ).count()
                == 0
            )
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                ).count()
                == 0
            )

    def test_update_action_filter_from_different_organization(self) -> None:
        """Test validation failure when action filter belongs to different organization"""
        other_org = self.create_organization()
        other_dcg = DataConditionGroup.objects.create(
            organization=other_org,
            logic_type=DataConditionGroup.Type.ALL,
        )

        data = {
            **self.valid_workflow,
            "actionFilters": [
                {
                    "id": str(other_dcg.id),
                    "logicType": "none",
                    "conditions": [],
                    "actions": [],
                }
            ],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
            status_code=400,
        )

        assert "does not belong to this workflow" in str(response.data)

        other_dcg.refresh_from_db()
        assert other_dcg.logic_type == DataConditionGroup.Type.ALL

    def test_update_action_from_different_organization(self) -> None:
        """Test validation failure when action belongs to different organization"""
        other_org = self.create_organization()
        other_dcg = DataConditionGroup.objects.create(
            organization=other_org,
            logic_type=DataConditionGroup.Type.ALL,
        )
        other_action = Action.objects.create(
            type=Action.Type.EMAIL,
            config={"target_type": ActionTarget.TEAM, "target_identifier": "1"},
            data={},
        )
        DataConditionGroupAction.objects.create(
            action=other_action,
            condition_group=other_dcg,
        )
        original_config = other_action.config.copy()

        data = {
            **self.valid_workflow,
            "actionFilters": [
                {
                    "logicType": "any",
                    "conditions": [],
                    "actions": [
                        {
                            "id": str(other_action.id),
                            "type": "email",
                            "config": {"targetType": "team", "targetIdentifier": "999"},
                            "data": {},
                        }
                    ],
                }
            ],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
            status_code=400,
        )

        assert "does not belong to this workflow" in str(response.data)

        other_action.refresh_from_db()
        assert other_action.config == original_config

    def test_update_action_filter_condition_from_different_organization(self) -> None:
        """Test that conditionGroupId in action filter conditions cannot reference another org's group"""
        other_org = self.create_organization()
        other_dcg = DataConditionGroup.objects.create(
            organization=other_org,
            logic_type=DataConditionGroup.Type.ALL,
        )
        original_condition_count = other_dcg.conditions.count()

        data = {
            **self.valid_workflow,
            "actionFilters": [
                {
                    "logicType": "any-short",
                    "conditions": [
                        {
                            "conditionGroupId": other_dcg.id,
                            "type": "issue_occurrences",
                            "comparison": {"value": 1},
                            "conditionResult": True,
                        }
                    ],
                    "actions": [],
                }
            ],
        }

        self.get_success_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
        )

        # Workflow should be updated successfully, but the conditionGroupId should be ignored
        self.workflow.refresh_from_db()
        action_filter_dcgs = self.workflow.workflowdataconditiongroup_set.all()
        for dcg_wrapper in action_filter_dcgs:
            assert dcg_wrapper.condition_group.organization_id == self.organization.id

        # Verify the other org's condition group was not modified
        other_dcg.refresh_from_db()
        assert other_dcg.conditions.count() == original_condition_count

    @mock.patch(
        "sentry.notifications.notification_action.registry.action_validator_registry.get",
        return_value=MockActionValidatorTranslator,
    )
    def test_update_rejects_unsupported_action_when_existing_trigger_is_activity(
        self, mock_action_validator: mock.MagicMock
    ) -> None:
        when_condition_group = self.create_data_condition_group(
            organization=self.organization,
            logic_type=DataConditionGroup.Type.ANY,
        )
        self.create_data_condition(
            condition_group=when_condition_group,
            type=Condition.SEER_ACTIVITY_TRIGGER,
            comparison=["rca_completed"],
            condition_result=True,
        )
        workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=when_condition_group,
        )

        data = {
            "name": workflow.name,
            "actionFilters": [
                {
                    "logicType": "any",
                    "conditions": [],
                    "actions": [
                        {
                            "type": Action.Type.PAGERDUTY,
                            "config": {
                                "targetIdentifier": "test",
                                "targetDisplay": "Test",
                                "targetType": "specific",
                            },
                            "data": {},
                            "integrationId": self.integration.id,
                        },
                    ],
                }
            ],
        }

        response = self.get_error_response(
            self.organization.slug,
            workflow.id,
            raw_data=data,
            status_code=400,
        )
        assert "not supported for activity triggers" in str(response.data)

    """
    Ensure data integrity for
    1. data condition and data condition group updates
    2. whether or not the request data is in the same organization or another
    3. whether or not the workflow originally had a data condition group or not
    2 x 2 x 2 scenarios = 8 tests
    """

    def test_update_trigger_conditions_from_same_organization(self) -> None:
        other_data_condition_group = self.create_data_condition_group(
            organization=self.organization,
            logic_type=DataConditionGroup.Type.ALL,
        )

        other_data_condition = self.create_data_condition(
            condition_group=other_data_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
            condition_result=True,
        )

        other_workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any-short",
                "conditions": [
                    {
                        "id": other_data_condition.id,
                        "type": "first_seen_event",
                        "comparison": True,
                        "conditionResult": True,
                    }
                ],
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
            status_code=400,
        )

        response_data = str(response.data).lower()

        assert "condition with id" in response_data and "not found" in response_data

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group is not None
        assert other_workflow.when_condition_group.conditions.count() == 1
        assert other_workflow.when_condition_group.conditions.first() == other_data_condition

    def test_update_trigger_conditions_from_same_organization_without_data_condition_group(
        self,
    ) -> None:
        workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=None,
        )

        other_data_condition_group = self.create_data_condition_group(
            organization=self.organization,
            logic_type=DataConditionGroup.Type.ALL,
        )

        other_data_condition = self.create_data_condition(
            condition_group=other_data_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
            condition_result=True,
        )

        other_workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any-short",
                "conditions": [
                    {
                        "id": other_data_condition.id,
                        "type": "first_seen_event",
                        "comparison": True,
                        "conditionResult": True,
                    }
                ],
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            workflow.id,
            raw_data=data,
            status_code=400,
        )

        response_data = str(response.data).lower()

        assert "condition with id" in response_data and "not found" in response_data

        workflow.refresh_from_db()

        assert workflow.when_condition_group_id != other_data_condition_group.id

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group is not None
        assert other_workflow.when_condition_group.conditions.count() == 1
        assert other_workflow.when_condition_group.conditions.first() == other_data_condition

    def test_update_trigger_conditions_from_different_organization(self) -> None:
        other_organization = self.create_organization()

        other_data_condition_group = self.create_data_condition_group(
            organization=other_organization,
            logic_type=DataConditionGroup.Type.ALL,
        )

        other_data_condition = self.create_data_condition(
            condition_group=other_data_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
            condition_result=True,
        )

        other_workflow = self.create_workflow(
            organization=other_organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any-short",
                "conditions": [
                    {
                        "id": other_data_condition.id,
                        "type": "first_seen_event",
                        "comparison": True,
                        "conditionResult": True,
                    }
                ],
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
            status_code=400,
        )

        response_data = str(response.data).lower()

        assert "condition with id" in response_data and "not found" in response_data

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group is not None
        assert other_workflow.when_condition_group.conditions.count() == 1
        assert other_workflow.when_condition_group.conditions.first() == other_data_condition

    def test_update_trigger_conditions_from_different_organization_without_data_condition_group(
        self,
    ) -> None:
        workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=None,
        )

        other_organization = self.create_organization()

        other_data_condition_group = self.create_data_condition_group(
            organization=other_organization,
            logic_type=DataConditionGroup.Type.ALL,
        )

        other_data_condition = self.create_data_condition(
            condition_group=other_data_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
            condition_result=True,
        )

        other_workflow = self.create_workflow(
            organization=other_organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any-short",
                "conditions": [
                    {
                        "id": other_data_condition.id,
                        "type": "first_seen_event",
                        "comparison": True,
                        "conditionResult": True,
                    }
                ],
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            workflow.id,
            raw_data=data,
            status_code=400,
        )

        response_data = str(response.data).lower()

        assert "condition with id" in response_data and "not found" in response_data

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group is not None
        assert other_workflow.when_condition_group.conditions.count() == 1
        assert other_workflow.when_condition_group.conditions.first() == other_data_condition

    def test_update_triggers_from_same_organization(self) -> None:
        other_data_condition_group = self.create_data_condition_group(
            organization=self.organization,
            logic_type=DataConditionGroup.Type.ALL,
        )

        other_workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "id": other_data_condition_group.id,
                "logicType": "any-short",
                "conditions": [],
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            self.workflow.id,
            raw_data=data,
            status_code=400,
        )

        response_data = str(response.data).lower()

        assert "invalid condition group id" in response_data

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group_id == other_data_condition_group.id

    def test_update_triggers_from_same_organization_without_data_condition_group(self) -> None:
        workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=None,
        )

        other_data_condition_group = self.create_data_condition_group(
            organization=self.organization,
            logic_type=DataConditionGroup.Type.ALL,
        )

        other_workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "id": other_data_condition_group.id,
                "logicType": "any-short",
                "conditions": [],
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            workflow.id,
            raw_data=data,
            status_code=400,
        )

        response_data = str(response.data).lower()

        assert "invalid condition group id" in response_data

        workflow.refresh_from_db()

        assert workflow.when_condition_group is None

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group_id == other_data_condition_group.id

    def test_update_triggers_from_different_organization(self) -> None:
        other_organization = self.create_organization()

        other_data_condition_group = self.create_data_condition_group(
            organization=other_organization,
            logic_type=DataConditionGroup.Type.ALL,
        )
        other_condition = self.create_data_condition(
            condition_group=other_data_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
        )

        other_workflow = self.create_workflow(
            organization=other_organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "id": other_data_condition_group.id,
                "logicType": "any-short",
                "conditions": [],
            },
        }

        handler = condition_handler_registry.get(Condition.FIRST_SEEN_EVENT)
        with mock.patch.object(handler, "is_internal", True):
            response = self.get_error_response(
                self.organization.slug,
                self.workflow.id,
                raw_data=data,
                status_code=400,
            )

        response_data = str(response.data).lower()

        assert "invalid condition group id" in response_data

        self.workflow.refresh_from_db()

        assert self.workflow.when_condition_group_id != other_data_condition_group.id

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group_id == other_data_condition_group.id

        other_data_condition_group.refresh_from_db()
        assert other_data_condition_group.logic_type == DataConditionGroup.Type.ALL
        other_condition.refresh_from_db()
        assert other_condition.condition_group_id == other_data_condition_group.id
        assert other_condition.type == Condition.FIRST_SEEN_EVENT
        assert other_condition.comparison is True

    def test_update_triggers_from_different_organization_without_data_condition_group(self) -> None:
        workflow = self.create_workflow(
            organization=self.organization,
            when_condition_group=None,
        )

        other_organization = self.create_organization()

        other_data_condition_group = self.create_data_condition_group(
            organization=other_organization,
            logic_type=DataConditionGroup.Type.ALL,
        )

        other_workflow = self.create_workflow(
            organization=other_organization,
            when_condition_group=other_data_condition_group,
        )

        data = {
            **self.valid_workflow,
            "triggers": {
                "id": other_data_condition_group.id,
                "logicType": "any-short",
                "conditions": [],
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            workflow.id,
            raw_data=data,
            status_code=400,
        )

        response_data = str(response.data).lower()

        assert "invalid condition group id" in response_data

        workflow.refresh_from_db()

        assert workflow.when_condition_group is None

        other_workflow.refresh_from_db()

        assert other_workflow.when_condition_group_id == other_data_condition_group.id


@cell_silo_test
class OrganizationDeleteWorkflowTest(OrganizationWorkflowDetailsBaseTest, BaseWorkflowTest):
    method = "DELETE"

    def tasks(self) -> AbstractContextManager[None]:
        return TaskRunner()

    def setUp(self) -> None:
        super().setUp()
        self.workflow = self.create_workflow(organization_id=self.organization.id)

    def test_readable_type_closed_for_delete_is_not_found(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, type=WorkflowType.INBOX
        )

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            self.get_error_response(self.organization.slug, inbox_workflow.id, status_code=404)

        inbox_workflow.refresh_from_db()

        assert inbox_workflow.status == ObjectStatus.ACTIVE

    def test_team_admin_can_delete_project_scoped_workflow(self) -> None:
        detector = self.create_detector(project=self.project)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        team_admin = self.create_user()
        self.create_member(
            team_roles=[(self.team, "admin")],
            user=team_admin,
            role="member",
            organization=self.organization,
        )
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(team_admin)

        with outbox_runner():
            self.get_success_response(self.organization.slug, self.workflow.id)

        self.workflow.refresh_from_db()
        assert self.workflow.status == ObjectStatus.PENDING_DELETION

    def test_team_contributor_cannot_delete_project_scoped_workflow(self) -> None:
        detector = self.create_detector(project=self.project)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        team_contributor = self.create_user()
        self.create_member(
            team_roles=[(self.team, "contributor")],
            user=team_contributor,
            role="member",
            organization=self.organization,
        )
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(team_contributor)

        self.get_error_response(self.organization.slug, self.workflow.id, status_code=403)

        self.workflow.refresh_from_db()
        assert self.workflow.status != ObjectStatus.PENDING_DELETION

    def test_team_admin_cannot_delete_detached_workflow(self) -> None:
        team_admin = self.create_user()
        self.create_member(
            team_roles=[(self.team, "admin")],
            user=team_admin,
            role="member",
            organization=self.organization,
        )
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(team_admin)

        self.get_error_response(self.organization.slug, self.workflow.id, status_code=403)

        self.workflow.refresh_from_db()
        assert self.workflow.status != ObjectStatus.PENDING_DELETION

    def test_simple(self) -> None:
        with outbox_runner():
            self.get_success_response(self.organization.slug, self.workflow.id)

        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow.id,
        ).exists()
        self.workflow.refresh_from_db()
        assert self.workflow.status == ObjectStatus.PENDING_DELETION

    def test_all_projects_workflow_requires_org_write(self) -> None:
        detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        self.organization.update_option("sentry:alerts_member_write", True)
        self.login_as(member)

        self.get_error_response(self.organization.slug, self.workflow.id, status_code=403)

        self.workflow.refresh_from_db()
        assert self.workflow.status != ObjectStatus.PENDING_DELETION

    def test_audit_entry(self) -> None:
        with outbox_runner():
            self.get_success_response(self.organization.slug, self.workflow.id)

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                target_object=self.workflow.id,
                event=audit_log.get_event_id("WORKFLOW_REMOVE"),
                actor=self.user,
            ).exists()

    def test_does_not_exist(self) -> None:
        with outbox_runner():
            response = self.get_error_response(self.organization.slug, 999999999)
            assert response.status_code == 404

        # Ensure it wasn't deleted
        assert not CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow.id,
        ).exists()

    def test_delete_configured_workflow__action(self) -> None:
        action_condition_group, action = self.create_workflow_action(workflow=self.workflow)

        with outbox_runner():
            self.get_success_response(self.organization.slug, self.workflow.id)

        # Ensure the workflow is scheduled for deletion
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow.id,
        ).exists()

        # Delete the workflow
        with self.tasks():
            run_scheduled_deletions()

        # Ensure action is removed
        assert not Action.objects.filter(id=action.id).exists()

    def test_delete_configured_workflow__action_condition(self) -> None:
        action_condition_group, action = self.create_workflow_action(workflow=self.workflow)

        with outbox_runner():
            self.get_success_response(self.organization.slug, self.workflow.id)

        # Ensure the workflow is scheduled for deletion
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow.id,
        ).exists()

        # Actually delete the workflow
        with self.tasks():
            run_scheduled_deletions()

        assert not DataConditionGroup.objects.filter(id=action_condition_group.id).exists()

    def test_without_permissions(self) -> None:
        # Create a workflow with a different organization
        new_org = self.create_organization()
        workflow = self.create_workflow(organization_id=new_org.id)

        with outbox_runner():
            response = self.get_error_response(self.organization.slug, workflow.id)
            assert response.status_code == 404

    def test_delete_dual_written_workflow_cleans_up_rule(self) -> None:
        rule = self.create_project_rule(project=self.project)
        self.create_alert_rule_workflow(
            rule_id=rule.id,
            workflow=self.workflow,
        )

        with outbox_runner():
            self.get_success_response(self.organization.slug, self.workflow.id)

        with self.tasks():
            run_scheduled_deletions()

        assert not Workflow.objects_for_deletion.filter(id=self.workflow.id).exists()
        assert not Rule.objects.filter(id=rule.id).exists()
        assert not AlertRuleWorkflow.objects.filter(rule_id=rule.id).exists()


@cell_silo_test
class OrganizationWorkflowProjectScopeProjectAccessTest(APITestCase, ProjectAccessTestMixin):
    endpoint = "sentry-api-0-organization-workflow-project-scope"

    def setUp(self) -> None:
        super().setUp()
        self.setup_project_access_test_data()
        self.login_as(self.limited_user)

    def test_cannot_access_workflow_from_inaccessible_project(self) -> None:
        self.get_error_response(
            self.organization.slug,
            self.other_workflow.id,
            status_code=403,
        )

    def test_can_access_workflow_from_accessible_project(self) -> None:
        response = self.get_success_response(self.organization.slug, self.user_workflow.id)

        assert response.data == {
            "projectIds": [str(self.user_project.id)],
            "includesAllProjects": False,
        }

    def test_scope_includes_all_projects_for_accessible_workflow(self) -> None:
        mixed_workflow = self.create_workflow(organization_id=self.organization.id)
        self.create_detector_workflow(workflow=mixed_workflow, detector=self.user_detector)
        self.create_detector_workflow(workflow=mixed_workflow, detector=self.other_detector)

        response = self.get_success_response(self.organization.slug, mixed_workflow.id)

        assert response.data == {
            "projectIds": [
                str(project_id)
                for project_id in sorted([self.user_project.id, self.other_project.id])
            ],
            "includesAllProjects": False,
        }


@cell_silo_test
class OrganizationWorkflowDetailsProjectAccessTest(APITestCase, ProjectAccessTestMixin):
    """
    Security tests to verify that project-level access is enforced when
    accessing individual workflows via the details endpoint.

    These tests ensure that users cannot access workflows connected to projects
    they don't have access to, even when specifying the workflow ID directly.
    This is a regression test for an IDOR vulnerability.
    """

    endpoint = "sentry-api-0-organization-workflow-details"

    def setUp(self) -> None:
        super().setUp()
        self.setup_project_access_test_data()

    def test_get_cannot_access_workflow_from_inaccessible_project(self) -> None:
        """
        Test that users cannot GET workflows connected only to projects they don't have access to.
        This is a regression test for an IDOR vulnerability.
        """
        self.login_as(self.limited_user)

        # User should NOT be able to get the other workflow
        self.get_error_response(
            self.organization.slug,
            self.other_workflow.id,
            status_code=403,
        )

    def test_get_can_access_workflow_from_accessible_project(self) -> None:
        """
        Test that users CAN GET workflows connected to projects they have access to.
        """
        self.login_as(self.limited_user)

        # User SHOULD be able to get their own workflow
        response = self.get_success_response(
            self.organization.slug,
            self.user_workflow.id,
        )
        assert response.data["id"] == str(self.user_workflow.id)

    def test_get_can_access_unattached_workflow(self) -> None:
        """
        Test that users can access workflows with no detector connections (org-level workflows).
        """
        self.login_as(self.limited_user)

        # User SHOULD be able to get unattached workflows
        response = self.get_success_response(
            self.organization.slug,
            self.unattached_workflow.id,
        )
        assert response.data["id"] == str(self.unattached_workflow.id)

    def test_put_cannot_modify_workflow_from_inaccessible_project(self) -> None:
        """
        Test that users cannot PUT (modify) workflows connected only to projects
        they don't have access to.
        """
        self.login_as(self.limited_user)

        # User should NOT be able to modify the other workflow
        self.get_error_response(
            self.organization.slug,
            self.other_workflow.id,
            method="PUT",
            raw_data={
                "name": "Hacked Workflow",
                "enabled": True,
                "config": {},
                "triggers": {"logicType": "any", "conditions": []},
                "actionFilters": [],
            },
            status_code=403,
        )

        # Verify the workflow was NOT modified
        self.other_workflow.refresh_from_db()
        assert self.other_workflow.name == "Other's Workflow"

    def test_delete_cannot_delete_workflow_from_inaccessible_project(self) -> None:
        """
        Test that users cannot DELETE workflows connected only to projects
        they don't have access to.
        """
        self.login_as(self.limited_user)

        # User should NOT be able to delete the other workflow
        self.get_error_response(
            self.organization.slug,
            self.other_workflow.id,
            method="DELETE",
            status_code=403,
        )

        # Verify the workflow was NOT deleted
        self.other_workflow.refresh_from_db()
        assert self.other_workflow.status != ObjectStatus.PENDING_DELETION

    def test_access_workflow_connected_to_multiple_projects_with_partial_access(self) -> None:
        """
        Test that users CAN access a workflow if they have access to at least one
        of its connected projects, even if they don't have access to all of them.
        """
        self.login_as(self.limited_user)

        # Create a workflow connected to BOTH projects
        multi_project_workflow = self.create_workflow(
            organization_id=self.organization.id, name="Multi-Project Workflow"
        )
        DetectorWorkflow.objects.create(
            workflow=multi_project_workflow, detector=self.user_detector
        )
        DetectorWorkflow.objects.create(
            workflow=multi_project_workflow, detector=self.other_detector
        )

        # User has access to one of the projects, so should be able to access the workflow
        response = self.get_success_response(
            self.organization.slug,
            multi_project_workflow.id,
        )
        assert response.data["id"] == str(multi_project_workflow.id)

    def test_all_projects_connection_grants_org_level_read_access(self) -> None:
        self.login_as(self.limited_user)
        workflow = self.create_workflow(
            organization_id=self.organization.id, name="All-Projects Workflow"
        )
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=workflow, detector=all_projects_detector)
        self.create_detector_workflow(workflow=workflow, detector=self.other_detector)

        response = self.get_success_response(self.organization.slug, workflow.id)

        assert response.data["id"] == str(workflow.id)

    def test_cannot_remove_detector_from_inaccessible_project(self) -> None:
        self.login_as(self.limited_user)
        multi_project_workflow = self.create_workflow(
            organization_id=self.organization.id, name="Multi-Project Workflow"
        )
        self.create_detector_workflow(workflow=multi_project_workflow, detector=self.user_detector)
        self.create_detector_workflow(workflow=multi_project_workflow, detector=self.other_detector)

        self.get_error_response(
            self.organization.slug,
            multi_project_workflow.id,
            method="PUT",
            raw_data={"name": multi_project_workflow.name, "detectorIds": [self.user_detector.id]},
            status_code=403,
        )

        assert DetectorWorkflow.objects.filter(
            workflow=multi_project_workflow, detector=self.other_detector
        ).exists()

    def create_mixed_project_workflow(self) -> Workflow:
        workflow = self.create_workflow(
            organization_id=self.organization.id, name="Mixed Workflow", enabled=True
        )
        self.create_detector_workflow(workflow=workflow, detector=self.user_detector)
        self.create_detector_workflow(workflow=workflow, detector=self.other_detector)
        return workflow

    def test_member_cannot_update_workflow_with_inaccessible_project(self) -> None:
        workflow = self.create_mixed_project_workflow()
        self.login_as(self.limited_user)

        self.get_error_response(
            self.organization.slug,
            workflow.id,
            method="PUT",
            raw_data={
                "name": "Updated Workflow",
                "enabled": False,
                "config": {},
                "triggers": {"logicType": "any", "conditions": []},
                "actionFilters": [],
            },
            status_code=403,
        )

        workflow.refresh_from_db()
        assert workflow.name == "Mixed Workflow"
        assert workflow.enabled is True

    def test_member_cannot_delete_workflow_with_inaccessible_project(self) -> None:
        workflow = self.create_mixed_project_workflow()
        self.login_as(self.limited_user)

        self.get_error_response(
            self.organization.slug, workflow.id, method="DELETE", status_code=403
        )

        workflow.refresh_from_db()
        assert workflow.status == ObjectStatus.ACTIVE
