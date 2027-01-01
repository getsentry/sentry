from collections.abc import Sequence
from typing import Any
from unittest import mock

import responses
from django.test import override_settings
from rest_framework.response import Response
from rest_framework.test import APIClient

from sentry import audit_log
from sentry.api.serializers import serialize
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.deletions.tasks.scheduled import run_scheduled_deletions
from sentry.grouping.grouptype import ErrorGroupType
from sentry.incidents.grouptype import MetricIssue
from sentry.models.organizationonboardingtask import (
    OnboardingTask,
    OnboardingTaskStatus,
    OrganizationOnboardingTask,
)
from sentry.seer import agent_token
from sentry.testutils.asserts import assert_org_audit_log_exists
from sentry.testutils.cases import APITestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import cell_silo_test
from sentry.types.group import PriorityLevel
from sentry.workflow_engine.defaults.detectors import ensure_default_all_projects_detector
from sentry.workflow_engine.models import (
    Action,
    DataCondition,
    DataConditionGroup,
    DataConditionGroupAction,
    DetectorWorkflow,
    Workflow,
    WorkflowDataConditionGroup,
    WorkflowFireHistory,
)
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.registry import condition_handler_registry
from sentry.workflow_engine.types import (
    FeatureGate,
    WorkflowEngineAPIOperation,
    WorkflowSettings,
    WorkflowType,
)
from sentry.workflow_engine.typings.notification_action import ActionTarget, ActionType
from tests.sentry.workflow_engine.endpoints.test_helpers import (
    GATE_FEATURE,
    GET_AND_PUT_ONLY_AVAILABILITY,
    assert_querysets_unchanged,
    override_workflow_api_availability,
    override_workflow_creation_limit,
)
from tests.sentry.workflow_engine.test_base import (
    BaseWorkflowTest,
    MockActionValidatorTranslator,
    ProjectAccessTestMixin,
)

AGENT_TOKEN_SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"


class OrganizationWorkflowAPITestCase(APITestCase):
    endpoint = "sentry-api-0-organization-workflow-index"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)


@cell_silo_test
class OrganizationWorkflowIndexBaseTest(OrganizationWorkflowAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.workflow = self.create_workflow(
            organization_id=self.organization.id, name="Apple Workflow"
        )
        self.workflow_two = self.create_workflow(
            organization_id=self.organization.id, name="Banana Workflow 2"
        )

        self.workflow_three = self.create_workflow(
            organization_id=self.organization.id, name="Green Apple Workflow 3"
        )

        # Only two workflows have fire histories.
        for workflow in [self.workflow, self.workflow_two]:
            WorkflowFireHistory.objects.create(
                workflow=workflow,
                group=self.group,
                event_id=self.event.event_id,
            )

    def test_simple(self) -> None:
        response = self.get_success_response(self.organization.slug, qs_params={"project": "-1"})
        assert response.data == serialize([self.workflow, self.workflow_two, self.workflow_three])

        # Verify X-Hits header is present and correct
        assert "X-Hits" in response
        hits = int(response["X-Hits"])
        assert hits == 3

    def test_only_returns_workflows_from_organization(self) -> None:
        other_org = self.create_organization()
        self.create_workflow(organization_id=other_org.id, name="Other Org Workflow")

        response = self.get_success_response(self.organization.slug, qs_params={"project": "-1"})
        assert len(response.data) == 3
        workflow_names = {w["name"] for w in response.data}
        assert "Other Org Workflow" not in workflow_names
        assert workflow_names == {
            self.workflow.name,
            self.workflow_two.name,
            self.workflow_three.name,
        }

    def test_empty_result(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "aaaaaaaaaaaaa"}
        )
        assert response.data == []

    def test_filter_by_ids(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(self.workflow.id)), ("id", str(self.workflow_two.id))],
        )
        assert len(response.data) == 2
        assert {w["id"] for w in response.data} == {
            str(self.workflow.id),
            str(self.workflow_two.id),
        }

        # Test with non-existent ID
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": "999999"},
        )
        assert len(response.data) == 0

        # Test with invalid ID format
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": "not-an-id"},
            status_code=400,
        )
        assert "id" in response.data
        assert "not a valid integer id" in str(response.data["id"])

    def test_sort_by_name(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "-name"}
        )
        assert [w["name"] for w in response.data] == [
            self.workflow_three.name,
            self.workflow_two.name,
            self.workflow.name,
        ]
        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "name"}
        )
        assert [w["name"] for w in response2.data] == [
            self.workflow.name,
            self.workflow_two.name,
            self.workflow_three.name,
        ]

    def test_sort_by_duplicated_name(self) -> None:
        fresh_org = self.create_organization(name="Fresh Org", owner=self.user)
        self.create_workflow(organization_id=fresh_org.id, name="Name")
        self.create_workflow(organization_id=fresh_org.id, name="Name")
        self.create_workflow(organization_id=fresh_org.id, name="Name")

        response1 = self.get_success_response(
            fresh_org.slug, qs_params={"project": "-1", "sortBy": "name"}
        )
        assert len(response1.data) == 3
        response2 = self.get_success_response(
            fresh_org.slug, qs_params={"project": "-1", "sortBy": "-name"}
        )
        assert [w["id"] for w in response2.data] == list(
            reversed([w["id"] for w in response1.data])
        )

    def test_sort_by_connected_detectors(self) -> None:
        detector = self.create_detector(project=self.project, name="A Test Detector")
        detector_two = self.create_detector(
            project=self.project, name="B Test Detector 2", type=MetricIssue.slug
        )

        self.create_detector_workflow(
            workflow=self.workflow,
            detector=detector,
        )
        self.create_detector_workflow(
            workflow=self.workflow,
            detector=detector_two,
        )

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "connectedDetectors"}
        )
        assert [w["name"] for w in response.data] == [
            self.workflow_two.name,
            self.workflow_three.name,
            self.workflow.name,
        ]

        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "-connectedDetectors"}
        )
        assert [w["name"] for w in response2.data] == [
            self.workflow.name,
            self.workflow_three.name,
            self.workflow_two.name,
        ]

    def test_priority_detector(self) -> None:
        """Test priorityDetector param - workflows connected to the specified detector appear first."""
        fresh_org = self.create_organization(name="Fresh Org", owner=self.user)
        fresh_project = self.create_project(
            organization=fresh_org,
            teams=[self.create_team(organization=fresh_org, members=[self.user])],
        )

        workflow_a = self.create_workflow(organization_id=fresh_org.id, name="Workflow A")
        workflow_b = self.create_workflow(organization_id=fresh_org.id, name="Workflow B")
        workflow_c = self.create_workflow(organization_id=fresh_org.id, name="Workflow C")

        detector_x = self.create_detector(
            project=fresh_project, name="Detector X", type=MetricIssue.slug
        )
        detector_y = self.create_detector(
            project=fresh_project, name="Detector Y", type=ErrorGroupType.slug
        )

        # workflow_a is connected to detector_x
        self.create_detector_workflow(workflow=workflow_a, detector=detector_x)
        # workflow_b is connected to detector_y
        self.create_detector_workflow(workflow=workflow_b, detector=detector_y)
        # workflow_c has no detector connection

        # Priority detector_x - workflow_a should come first
        response = self.get_success_response(
            fresh_org.slug, qs_params={"project": "-1", "priorityDetector": str(detector_x.id)}
        )
        assert response.data[0]["name"] == workflow_a.name

        # Priority detector_y - workflow_b should come first
        response2 = self.get_success_response(
            fresh_org.slug, qs_params={"project": "-1", "priorityDetector": str(detector_y.id)}
        )
        assert response2.data[0]["name"] == workflow_b.name

        # Can combine with sortBy - priority detector still comes first, then sorted by name
        response3 = self.get_success_response(
            fresh_org.slug,
            qs_params={"project": "-1", "priorityDetector": str(detector_x.id), "sortBy": "-name"},
        )
        # workflow_a (priority) first, then others sorted by -name (C before B)
        assert response3.data[0]["name"] == workflow_a.name
        assert response3.data[1]["name"] == workflow_c.name
        assert response3.data[2]["name"] == workflow_b.name

    def test_priority_detector_invalid_format(self) -> None:
        """Test error handling for invalid priorityDetector format."""
        response = self.get_error_response(
            self.organization.slug, qs_params={"priorityDetector": "not-a-number"}
        )
        assert "priorityDetector" in response.data

    def test_invalid_sort_by(self) -> None:
        response = self.get_error_response(
            self.organization.slug, qs_params={"sortBy": "not_a_valid_sort_by_field"}
        )
        assert "sortBy" in response.data

    FAKE_SLACK_CONFIG = {
        "target_identifier": "1",
        "target_type": ActionTarget.SPECIFIC,
        "target_display": "Bufo Bill",
    }

    FAKE_EMAIL_CONFIG = {
        "target_identifier": None,
        "target_type": ActionTarget.ISSUE_OWNERS,
    }

    def _create_action_for_workflow(
        self, workflow: Workflow, action_type: Action.Type, config: dict[str, Any]
    ) -> Action:
        action = self.create_action(
            type=action_type,
            data={},
            config=config,
        )
        dcg = self.create_data_condition_group(organization=self.organization)
        self.create_data_condition_group_action(condition_group=dcg, action=action)
        self.create_workflow_data_condition_group(condition_group=dcg, workflow=workflow)
        return action

    def test_sort_by_actions(self) -> None:
        # workflow gets 2 actions, workflow_two/workflow_three get none.
        self._create_action_for_workflow(self.workflow, Action.Type.SLACK, self.FAKE_SLACK_CONFIG)
        self._create_action_for_workflow(self.workflow, Action.Type.EMAIL, self.FAKE_EMAIL_CONFIG)

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "actions"}
        )
        assert [w["name"] for w in response.data] == [
            self.workflow_two.name,
            self.workflow_three.name,
            self.workflow.name,
        ]

        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "-actions"}
        )
        assert [w["name"] for w in response2.data][0] == [
            self.workflow.name,
            self.workflow_three.name,
            self.workflow_two.name,
        ][0]

    def test_sort_by_last_triggered(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "lastTriggered"}
        )
        # in ascending order, un-triggered is first.
        assert [w["name"] for w in response.data] == [
            self.workflow_three.name,
            self.workflow.name,
            self.workflow_two.name,
        ]

        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "sortBy": "-lastTriggered"}
        )
        assert [w["name"] for w in response2.data] == [
            self.workflow_two.name,
            self.workflow.name,
            self.workflow_three.name,
        ]

    def test_query_filter_by_name(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "query": "apple"}
        )
        assert len(response.data) == 2
        assert {self.workflow.name, self.workflow_three.name} == {w["name"] for w in response.data}

        # With tag syntax, exact only.
        assert (
            self.get_success_response(
                self.organization.slug, qs_params={"project": "-1", "query": "name:apple"}
            ).data
            == []
        )

        assert (
            self.get_success_response(
                self.organization.slug,
                qs_params={"project": "-1", "query": 'name:"apple workflow"'},
            ).data[0]["name"]
            == self.workflow.name
        )

        # wildcard
        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "query": "name:ap*"}
        )
        assert len(response2.data) == 1
        assert response2.data[0]["name"] == self.workflow.name

        # Non-match
        response3 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "query": "Chicago"}
        )
        assert len(response3.data) == 0

    def test_query_invalid_key(self) -> None:
        response = self.get_error_response(
            self.organization.slug, qs_params={"query": "invalid_key:value"}, status_code=400
        )
        assert "query" in response.data
        assert "Invalid key for this search: invalid_key" in str(response.data["query"])

    def test_filter_by_project(self) -> None:
        self.create_detector_workflow(
            workflow=self.workflow, detector=self.create_detector(project=self.project)
        )
        self.create_detector_workflow(
            workflow=self.workflow_two, detector=self.create_detector(project=self.project)
        )

        other_project = self.create_project(organization=self.organization, name="Other Project")
        self.create_detector_workflow(
            workflow=self.workflow_three, detector=self.create_detector(project=other_project)
        )

        response = self.get_success_response(
            self.organization.slug, qs_params=[("project", self.project.id)]
        )
        assert len(response.data) == 2
        assert {self.workflow.name, self.workflow_two.name} == {w["name"] for w in response.data}

        response2 = self.get_success_response(
            self.organization.slug,
            qs_params=[("project", other_project.id), ("project", self.project.id)],
        )
        assert len(response2.data) == 3
        assert {self.workflow.name, self.workflow_three.name, self.workflow_two.name} == {
            w["name"] for w in response2.data
        }

        # Make sure slugs work too.
        slug_response = self.get_success_response(
            self.organization.slug, qs_params=[("projectSlug", self.project.slug)]
        )
        assert len(slug_response.data) == 2
        assert {self.workflow.name, self.workflow_two.name} == {
            w["name"] for w in slug_response.data
        }

        empty_project = self.create_project(organization=self.organization, name="Empty Project")
        assert not self.get_success_response(
            self.organization.slug, qs_params=[("project", empty_project.id)]
        ).data

    def test_all_projects_id_sentinel_includes_detached_workflows(self) -> None:
        self.create_detector_workflow(
            workflow=self.workflow, detector=self.create_detector(project=self.project)
        )

        response = self.get_success_response(self.organization.slug, qs_params={"project": "-1"})

        assert {workflow["id"] for workflow in response.data} == {
            str(self.workflow.id),
            str(self.workflow_two.id),
            str(self.workflow_three.id),
        }

    def test_filter_by_project_includes_workflow_attached_to_all_projects_detector(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(
            workflow=self.workflow,
            detector=all_projects_detector,
        )

        response = self.get_success_response(
            self.organization.slug, qs_params=[("project", self.project.id)]
        )

        assert str(self.workflow.id) in {workflow["id"] for workflow in response.data}

    def test_no_project_filter_scopes_to_member_projects_in_open_membership_org(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        member_project = self.create_project(
            organization=self.organization, teams=[self.create_team(members=[self.user])]
        )
        non_member_project = self.create_project(
            organization=self.organization, teams=[self.create_team()]
        )
        non_member_detector = self.create_detector(project=non_member_project)
        self.create_detector_workflow(
            workflow=self.workflow, detector=self.create_detector(project=member_project)
        )
        self.create_detector_workflow(workflow=self.workflow_two, detector=non_member_detector)

        response = self.get_success_response(self.organization.slug)
        assert {w["id"] for w in response.data} == {str(self.workflow.id)}

        for qs_params in (
            {"project": "-1"},
            {"project": str(non_member_project.id)},
            {"id": str(self.workflow_two.id)},
            {"detector": str(non_member_detector.id)},
        ):
            response = self.get_success_response(self.organization.slug, qs_params=qs_params)
            assert str(self.workflow_two.id) in {w["id"] for w in response.data}, qs_params

    def test_no_project_filter_excludes_detached_workflows(self) -> None:
        self.create_detector_workflow(
            workflow=self.workflow, detector=self.create_detector(project=self.project)
        )

        response = self.get_success_response(self.organization.slug)
        assert {w["id"] for w in response.data} == {str(self.workflow.id)}

        for qs_params in (
            {"project": "-1"},
            {"projectSlug": "$all"},
            {"id": str(self.workflow_two.id)},
        ):
            response = self.get_success_response(self.organization.slug, qs_params=qs_params)
            assert str(self.workflow_two.id) in {w["id"] for w in response.data}, qs_params

    def test_query_filter_by_action(self) -> None:
        self._create_action_for_workflow(self.workflow, Action.Type.SLACK, self.FAKE_SLACK_CONFIG)
        self._create_action_for_workflow(self.workflow, Action.Type.SLACK, self.FAKE_SLACK_CONFIG)
        self._create_action_for_workflow(
            self.workflow_two, Action.Type.EMAIL, self.FAKE_EMAIL_CONFIG
        )

        # Two actions should match, but they are from the same workflow so we only expect
        # one result.
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "query": "action:slack"}
        )
        assert len(response.data) == 1
        assert response.data[0]["name"] == self.workflow.name

        # No partial matches with tags.
        assert (
            self.get_success_response(
                self.organization.slug, qs_params={"project": "-1", "query": "action:sla"}
            ).data
            == []
        )

        assert (
            self.get_success_response(
                self.organization.slug, qs_params={"project": "-1", "query": "Slack"}
            ).data[0]["name"]
            == self.workflow.name
        )

        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "query": "action:discord"}
        )
        assert len(response2.data) == 0

        response3 = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "query": "action:[slack,email]"}
        )
        assert len(response3.data) == 2
        assert {self.workflow.name, self.workflow_two.name} == {w["name"] for w in response3.data}

    def test_filter_by_detector(self) -> None:
        project_1 = self.create_project(organization=self.organization)
        project_2 = self.create_project(organization=self.organization)
        project_3 = self.create_project(organization=self.organization)

        detector_1 = self.create_detector(project=project_1, name="Detector 1")
        detector_2 = self.create_detector(project=project_2, name="Detector 2")
        detector_3 = self.create_detector(project=project_3, name="Detector 3")

        self.create_detector_workflow(workflow=self.workflow, detector=detector_1)
        self.create_detector_workflow(workflow=self.workflow_two, detector=detector_2)
        self.create_detector_workflow(workflow=self.workflow_three, detector=detector_3)

        # Filter by single detector
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"detector": str(detector_1.id)},
        )
        assert len(response.data) == 1
        assert response.data[0]["name"] == self.workflow.name

        # Filter by multiple detectors
        response2 = self.get_success_response(
            self.organization.slug,
            qs_params=[
                ("detector", str(detector_1.id)),
                ("detector", str(detector_2.id)),
            ],
        )
        assert len(response2.data) == 2
        assert {w["name"] for w in response2.data} == {self.workflow.name, self.workflow_two.name}

        # Filter by non-existent detector ID returns no results
        response3 = self.get_success_response(
            self.organization.slug,
            qs_params={"detector": "999999"},
        )
        assert len(response3.data) == 0

        # Invalid detector ID format returns error
        response4 = self.get_error_response(
            self.organization.slug,
            qs_params={"detector": "not-an-id"},
            status_code=400,
        )
        assert "detector" in response4.data
        assert "not a valid integer id" in str(response4.data["detector"])

    def test_compound_query(self) -> None:
        self.create_detector_workflow(
            workflow=self.workflow, detector=self.create_detector(project=self.project)
        )
        self._create_action_for_workflow(self.workflow, Action.Type.SLACK, self.FAKE_SLACK_CONFIG)

        # Same project, no action.
        self.create_detector_workflow(
            workflow=self.workflow_two, detector=self.create_detector(project=self.project)
        )

        # Different project, same action.
        self.create_detector_workflow(
            workflow=self.workflow_three,
            detector=self.create_detector(project=self.create_project()),
        )
        self._create_action_for_workflow(
            self.workflow_three, Action.Type.SLACK, self.FAKE_SLACK_CONFIG
        )

        response = self.get_success_response(
            self.organization.slug, qs_params={"query": "action:slack", "project": self.project.id}
        )
        assert len(response.data) == 1

    def test_query_by_created_by_me(self) -> None:
        self.workflow.update(created_by_id=self.user.id)
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": "-1", "query": "created_by:me"}
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.workflow.id)

    def test_query_by_created_by_email(self) -> None:
        other_user = self.create_user(email="other@example.com")
        self.workflow.update(created_by_id=self.user.id)
        self.workflow_two.update(created_by_id=other_user.id)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": "-1", "query": f"created_by:{self.user.email}"},
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.workflow.id)

        response2 = self.get_success_response(
            self.organization.slug,
            qs_params={"project": "-1", "query": f"created_by:{other_user.email}"},
        )
        assert len(response2.data) == 1
        assert response2.data[0]["id"] == str(self.workflow_two.id)

    def test_query_by_created_by_negation(self) -> None:
        self.workflow.update(created_by_id=self.user.id)
        self.workflow_two.update(created_by_id=self.user.id)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": "-1", "query": f"!created_by:{self.user.email}"},
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.workflow_three.id)

    def test_query_by_created_by_multiple(self) -> None:
        other_user = self.create_user(email="other@example.com")
        self.workflow.update(created_by_id=self.user.id)
        self.workflow_two.update(created_by_id=other_user.id)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": "-1",
                "query": f"created_by:[{self.user.email},{other_user.email}]",
            },
        )
        assert len(response.data) == 2
        assert {w["id"] for w in response.data} == {
            str(self.workflow.id),
            str(self.workflow_two.id),
        }

    def test_query_by_created_by_negated_list(self) -> None:
        other_user = self.create_user(email="other@example.com")
        self.workflow.update(created_by_id=self.user.id)
        self.workflow_two.update(created_by_id=other_user.id)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": "-1",
                "query": f"!created_by:[{self.user.email},{other_user.email}]",
            },
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.workflow_three.id)

    def test_query_by_created_by_invalid_user(self) -> None:
        self.workflow.update(created_by_id=self.user.id)
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"query": "created_by:nonexistent@example.com"},
        )
        assert len(response.data) == 0

    def test_filter_with_multiple_types_including_type_closed_for_list_returns_error(
        self,
    ) -> None:
        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            response = self.get_error_response(
                self.organization.slug, qs_params={"type": ["alert", "inbox"]}, status_code=400
            )

        assert "inbox" in str(response.data)

    def test_filter_by_invalid_workflow_type_returns_error(self) -> None:
        response = self.get_error_response(
            self.organization.slug, qs_params={"type": "bogus"}, status_code=400
        )

        assert "Invalid workflow type" in str(response.data)

    def test_readable_type_closed_for_list_is_not_returned(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, name="Inbox Workflow", type=WorkflowType.INBOX
        )

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            response = self.get_success_response(
                self.organization.slug, qs_params={"project": "-1"}
            )

        assert str(inbox_workflow.id) not in {w["id"] for w in response.data}

    def test_type_open_for_list_is_returned(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, name="Inbox Workflow", type=WorkflowType.INBOX
        )

        with override_workflow_api_availability(
            WorkflowType.INBOX, WorkflowSettings.DEFAULT_API_AVAILABILITY
        ):
            response = self.get_success_response(
                self.organization.slug, qs_params={"project": "-1", "type": "inbox"}
            )

        assert [w["id"] for w in response.data] == [str(inbox_workflow.id)]

    def test_list_feature_gate_off_rejects_filtering_by_the_type(self) -> None:
        with (
            self.feature({GATE_FEATURE: False}),
            override_workflow_api_availability(
                WorkflowType.ALERT, {WorkflowEngineAPIOperation.LIST: FeatureGate(GATE_FEATURE)}
            ),
        ):
            response = self.get_error_response(
                self.organization.slug, qs_params={"type": "alert"}, status_code=400
            )

        assert "Invalid workflow type" in str(response.data)

    def test_list_feature_gate_on_returns_the_type(self) -> None:
        with (
            self.feature({GATE_FEATURE: True}),
            override_workflow_api_availability(
                WorkflowType.ALERT, {WorkflowEngineAPIOperation.LIST: FeatureGate(GATE_FEATURE)}
            ),
        ):
            response = self.get_success_response(
                self.organization.slug, qs_params={"project": "-1"}
            )

        assert {w["id"] for w in response.data} == {
            str(self.workflow.id),
            str(self.workflow_two.id),
            str(self.workflow_three.id),
        }


@cell_silo_test
class OrganizationWorkflowCreateTest(OrganizationWorkflowAPITestCase, BaseWorkflowTest):
    method = "POST"

    def setUp(self) -> None:
        super().setUp()
        self.integration, self.org_integration = self.create_provider_integration_for(
            provider="slack", organization=self.organization, user=self.user
        )
        self.valid_workflow = {
            "name": "Test Workflow",
            "enabled": True,
            "config": {},
            "triggers": {"logicType": "any", "conditions": []},
            "actionFilters": [],
        }
        self.member_user = self.create_user()
        self.create_member(
            team_roles=[(self.team, "contributor")],
            user=self.member_user,
            role="member",
            organization=self.organization,
        )
        self.team_admin_user = self.create_user()
        self.create_member(
            team_roles=[(self.team, "admin")],
            user=self.team_admin_user,
            role="member",
            organization=self.organization,
        )
        self.basic_condition = [
            {
                "type": Condition.ISSUE_OCCURRENCES.value,
                "comparison": {"value": 1},
                "conditionResult": True,
            }
        ]
        self.basic_trigger = [
            {
                "type": Condition.FIRST_SEEN_EVENT,
                "comparison": True,
                "conditionResult": True,
            }
        ]
        self.sentry_app, _ = self.create_sentry_app_with_schema()
        self.sentry_app_settings = [
            {"name": "alert_prefix", "value": "[Not Good]"},
            {"name": "channel", "value": "#ignored-errors"},
            {"name": "best_emoji", "value": ":fire:"},
            {"name": "teamId", "value": "1"},
            {"name": "assigneeId", "value": "3"},
        ]

    def _workflow_creation_model_counts(self) -> tuple[int, int, int, int, int, int, int]:
        return (
            Workflow.objects.count(),
            DataConditionGroup.objects.count(),
            DataCondition.objects.count(),
            Action.objects.count(),
            WorkflowDataConditionGroup.objects.count(),
            DataConditionGroupAction.objects.count(),
            DetectorWorkflow.objects.count(),
        )

    def _create_agent_client(self, user_id: int, scopes: list[str]) -> APIClient:
        token, _ = agent_token.encode_agent_token(
            user_id=user_id,
            organization_id=self.organization.id,
            scopes=scopes,
            session_id="workflow-create",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def _assert_create_rejected_without_writes(
        self, data: dict[str, Any], status_code: int = 403
    ) -> Response:
        model_counts = self._workflow_creation_model_counts()
        workflow_data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any-short",
                "conditions": self.basic_trigger,
            },
            "actionFilters": [
                {
                    "logicType": "any",
                    "conditions": self.basic_condition,
                    "actions": [
                        {
                            "type": Action.Type.EMAIL,
                            "config": {"targetType": "issue_owners"},
                            "data": {"fallthroughType": "ActiveMembers"},
                        }
                    ],
                }
            ],
            **data,
        }

        response = self.get_error_response(
            self.organization.slug,
            raw_data=workflow_data,
            status_code=status_code,
        )

        assert self._workflow_creation_model_counts() == model_counts
        return response

    def test_create_rejects_client_action_id(self) -> None:
        self._assert_create_rejected_without_writes(
            {
                "actionFilters": [
                    {
                        "logicType": "any",
                        "conditions": [],
                        "actions": [
                            {
                                "id": 2**62,
                                "type": Action.Type.EMAIL,
                                "config": {"targetType": "issue_owners"},
                                "data": {},
                            }
                        ],
                    }
                ]
            },
            status_code=400,
        )

    def test_create_rejects_inbox_default_key(self) -> None:
        with override_workflow_api_availability(
            WorkflowType.INBOX, WorkflowSettings.DEFAULT_API_AVAILABILITY
        ):
            response = self._assert_create_rejected_without_writes(
                {"type": "inbox", "config": {"defaultKey": "inbox_default"}}, status_code=400
            )
        assert response.data == {"config": ["defaultKey is read-only."]}

    def test_create_rejects_internal_trigger(self) -> None:
        handler = condition_handler_registry.get(Condition.FIRST_SEEN_EVENT)
        with mock.patch.object(handler, "is_internal", True):
            self._assert_create_rejected_without_writes(
                {"triggers": {"logicType": "any-short", "conditions": self.basic_trigger}},
                status_code=400,
            )

    def test_create_rejects_internal_action_filter(self) -> None:
        handler = condition_handler_registry.get(Condition.ISSUE_OCCURRENCES)
        with mock.patch.object(handler, "is_internal", True):
            response = self._assert_create_rejected_without_writes(
                {
                    "actionFilters": [
                        {"logicType": "any", "conditions": self.basic_condition, "actions": []}
                    ]
                },
                status_code=400,
            )
        assert "Internal conditions cannot be configured through the API." in str(
            response.data["actionFilters"]
        )

    def test_create_rejects_internal_group_reference(self) -> None:
        group = self.create_data_condition_group()
        self.create_data_condition(
            condition_group=group, type=Condition.FIRST_SEEN_EVENT, comparison=True
        )
        handler = condition_handler_registry.get(Condition.FIRST_SEEN_EVENT)
        with mock.patch.object(handler, "is_internal", True):
            self._assert_create_rejected_without_writes(
                {"triggers": {"id": group.id, "logicType": "any-short"}}, status_code=400
            )

    @mock.patch("sentry.workflow_engine.endpoints.validators.base.workflow.create_audit_entry")
    def test_create_workflow__basic(self, mock_audit: mock.MagicMock) -> None:
        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert new_workflow.name == self.valid_workflow["name"]

        mock_audit.assert_called_once_with(
            request=mock.ANY,
            organization=self.organization,
            target_object=new_workflow.id,
            event=audit_log.get_event_id("WORKFLOW_ADD"),
            data=new_workflow.get_audit_log_data(),
        )

    def test_create_workflow__with_owner(self) -> None:
        self.valid_workflow["owner"] = f"user:{self.user.id}"
        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(new_workflow)
        assert response.data["owner"] == f"user:{self.user.id}"
        assert new_workflow.owner_user_id == self.user.id

    def test_create_workflow__with_environment(self) -> None:
        self.valid_workflow["environment"] = self.environment.name
        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(new_workflow)
        assert response.data["environment"] == self.environment.name
        assert new_workflow.environment_id == self.environment.id

    def test_create_workflow__with_config(self) -> None:
        self.valid_workflow["config"] = {"frequency": 100}
        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(new_workflow)

    def test_create_workflow__no_config(self) -> None:
        del self.valid_workflow["config"]
        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(new_workflow)

    def test_create_without_type_creates_an_alert(self) -> None:
        response = self.get_success_response(self.organization.slug, raw_data=self.valid_workflow)

        assert response.data["type"] == "alert"

        assert Workflow.objects.get(id=response.data["id"]).type == WorkflowType.ALERT

    def test_create_completes_alert_onboarding_task(self) -> None:
        detector = self.create_detector(project=self.project)

        self.get_success_response(
            self.organization.slug,
            raw_data={**self.valid_workflow, "detectorIds": [detector.id]},
        )

        task = OrganizationOnboardingTask.objects.get(
            organization=self.organization, task=OnboardingTask.ALERT_RULE
        )
        assert task.status == OnboardingTaskStatus.COMPLETE
        assert task.user_id == self.user.id
        assert task.project_id == self.project.id

    def test_create_with_multiple_projects_completes_alert_onboarding_task(self) -> None:
        detectors = [
            self.create_detector(project=self.project),
            self.create_detector(project=self.create_project(organization=self.organization)),
        ]

        self.get_success_response(
            self.organization.slug,
            raw_data={**self.valid_workflow, "detectorIds": [d.id for d in detectors]},
        )

        task = OrganizationOnboardingTask.objects.get(
            organization=self.organization, task=OnboardingTask.ALERT_RULE
        )
        assert task.status == OnboardingTaskStatus.COMPLETE
        assert task.project_id is None

    def test_create_with_all_projects_detector_records_no_project(self) -> None:
        detectors = [
            self.create_detector(project=self.project),
            ensure_default_all_projects_detector(self.organization.id),
        ]

        self.get_success_response(
            self.organization.slug,
            raw_data={**self.valid_workflow, "detectorIds": [d.id for d in detectors]},
        )

        task = OrganizationOnboardingTask.objects.get(
            organization=self.organization, task=OnboardingTask.ALERT_RULE
        )
        assert task.status == OnboardingTaskStatus.COMPLETE
        assert task.project_id is None

    def test_create_with_only_metric_detectors_skips_alert_onboarding_task(self) -> None:
        metric_detector = self.create_detector(project=self.project, type=MetricIssue.slug)

        self.get_success_response(
            self.organization.slug,
            raw_data={**self.valid_workflow, "detectorIds": [metric_detector.id]},
        )

        assert not OrganizationOnboardingTask.objects.filter(
            organization=self.organization, task=OnboardingTask.ALERT_RULE
        ).exists()

    def test_create_with_metric_and_issue_detectors_completes_alert_onboarding_task(self) -> None:
        detectors = [
            self.create_detector(project=self.project, type=MetricIssue.slug),
            self.create_detector(project=self.project, type=ErrorGroupType.slug),
        ]

        self.get_success_response(
            self.organization.slug,
            raw_data={**self.valid_workflow, "detectorIds": [d.id for d in detectors]},
        )

        task = OrganizationOnboardingTask.objects.get(
            organization=self.organization, task=OnboardingTask.ALERT_RULE
        )
        assert task.status == OnboardingTaskStatus.COMPLETE

    def test_create_detached_completes_alert_onboarding_task(self) -> None:
        self.get_success_response(self.organization.slug, raw_data=self.valid_workflow)

        task = OrganizationOnboardingTask.objects.get(
            organization=self.organization, task=OnboardingTask.ALERT_RULE
        )
        assert task.status == OnboardingTaskStatus.COMPLETE
        assert task.project_id is None

    def test_create_rejects_type_closed_for_post(self) -> None:
        with assert_querysets_unchanged(workflows=Workflow.objects.all()):
            response = self.get_error_response(
                self.organization.slug,
                raw_data={**self.valid_workflow, "type": "inbox"},
                status_code=400,
            )

        assert response.data == {"type": ["Invalid workflow type: inbox"]}

    def test_create_rejects_unknown_type(self) -> None:
        with assert_querysets_unchanged(workflows=Workflow.objects.all()):
            response = self.get_error_response(
                self.organization.slug,
                raw_data={**self.valid_workflow, "type": "bogus"},
                status_code=400,
            )

        assert response.data == {"type": ["Invalid workflow type: bogus"]}

    def test_create_with_type_open_for_post_creates_that_type(self) -> None:
        with override_workflow_api_availability(
            WorkflowType.INBOX, WorkflowSettings.DEFAULT_API_AVAILABILITY
        ):
            response = self.get_success_response(
                self.organization.slug, raw_data={**self.valid_workflow, "type": "inbox"}
            )

        assert response.data["type"] == "inbox"

        assert Workflow.objects.get(id=response.data["id"]).type == WorkflowType.INBOX
        assert not OrganizationOnboardingTask.objects.filter(
            organization=self.organization, task=OnboardingTask.ALERT_RULE
        ).exists()

    def test_create_is_rejected_when_post_feature_gate_is_off(self) -> None:
        with (
            self.feature({GATE_FEATURE: False}),
            override_workflow_api_availability(
                WorkflowType.ALERT, {WorkflowEngineAPIOperation.POST: FeatureGate(GATE_FEATURE)}
            ),
            assert_querysets_unchanged(workflows=Workflow.objects.all()),
        ):
            response = self.get_error_response(
                self.organization.slug, raw_data=self.valid_workflow, status_code=400
            )

        assert response.data == {"type": ["Invalid workflow type: alert"]}

    def test_create_over_creation_limit_returns_400(self) -> None:
        self.create_workflow(organization_id=self.organization.id)

        with (
            override_workflow_creation_limit(WorkflowType.ALERT, 1),
            assert_querysets_unchanged(workflows=Workflow.objects.all()),
        ):
            response = self.get_error_response(
                self.organization.slug, raw_data=self.valid_workflow, status_code=400
            )

        assert response.data == ["You may not exceed 1 alert workflows per organization."]

    def test_create_workflow__rejects_action_filter_in_triggers(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": self.basic_condition,
        }

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert "is not a valid workflow_trigger condition" in str(response.data)
        assert response.data["code"] == "invalid_trigger_condition"

    def test_create_workflow__rejects_frequency_trigger(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [
                {"type": "event_frequency_count", "comparison": {"interval": "1h", "value": 10}}
            ],
        }
        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert response.data["code"] == "invalid_trigger_condition"

    def test_create_workflow__rejects_operator_condition_in_triggers(self) -> None:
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
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert "is not a valid workflow_trigger condition" in str(response.data)
        assert response.data["code"] == "invalid_trigger_condition"
        assert not Workflow.objects.filter(name=self.valid_workflow["name"]).exists()

    def test_create_workflow__rejects_operator_condition_in_action_filters(self) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [
                    {
                        "type": Condition.EQUAL.value,
                        "comparison": 1,
                        "conditionResult": True,
                    }
                ],
                "actions": [],
            }
        ]

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert "is not a valid action_filter condition" in str(response.data)
        assert response.data["code"] == "invalid_filter_condition"

    def test_create_workflow__unknown_environment(self) -> None:
        self.valid_workflow["environment"] = "no-such-environment"

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert response.data["environment"] == ["Environment is not part of this organization"]
        assert response.data["code"] == "environment_not_found"
        assert list(response.data)[-1] == "code"

    def test_create_workflow__with_triggers_valid_logic_type(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": self.basic_trigger,
        }

        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(new_workflow)

    def test_create_workflow__condition_result_defaults_to_true(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [{"type": Condition.FIRST_SEEN_EVENT, "comparison": True}],
        }
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [
                    {
                        "type": Condition.ISSUE_PRIORITY_DEESCALATING.value,
                        "comparison": PriorityLevel.HIGH,
                    }
                ],
                "actions": [],
            }
        ]

        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.data["triggers"]["conditions"][0]["conditionResult"] is True
        assert response.data["actionFilters"][0]["conditions"][0]["conditionResult"] is True

    def test_create_workflow__rejects_object_condition_result_in_triggers(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "any-short",
            "conditions": [
                {"type": Condition.EVERY_EVENT.value, "comparison": True, "conditionResult": {}}
            ],
        }
        counts_before = self._workflow_creation_model_counts()

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )

        assert "must be a boolean" in str(response.data)
        assert self._workflow_creation_model_counts() == counts_before

    def test_create_workflow__rejects_object_condition_result_in_action_filters(self) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [{**self.basic_condition[0], "conditionResult": {}}],
                "actions": [],
            }
        ]
        counts_before = self._workflow_creation_model_counts()

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )

        assert "must be a boolean" in str(response.data)
        assert self._workflow_creation_model_counts() == counts_before

    def test_create_workflow__with_triggers_invalid_logic_type(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "all",
            "conditions": self.basic_trigger,
        }

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert "logic type must be 'any-short'" in str(response.data).lower()

    def test_create_workflow__assigned_to_in_org(self) -> None:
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
            self.organization.slug,
            raw_data=self.valid_workflow,
        )
        assert response.status_code == 201

    def test_create_workflow__assigned_to_foreign_team(self) -> None:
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
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert "not part of the organization" in str(response.data).lower()

    def test_create_workflow__assigned_to_foreign_member(self) -> None:
        other_org = self.create_organization()
        other_user = self.create_user()
        self.create_member(organization=other_org, user=other_user)
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": [
                    {
                        "type": Condition.ASSIGNED_TO.value,
                        "comparison": {"targetType": "Member", "targetIdentifier": other_user.id},
                        "conditionResult": True,
                    }
                ],
                "actions": [],
            }
        ]

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert "not part of the organization" in str(response.data).lower()

    def test_create_workflow__assigned_to_foreign_team_in_trigger(self) -> None:
        other_org = self.create_organization()
        other_team = self.create_team(organization=other_org)
        self.valid_workflow["triggers"] = {
            "logicType": "any",
            "conditions": [
                {
                    "type": Condition.ASSIGNED_TO.value,
                    "comparison": {"targetType": "Team", "targetIdentifier": other_team.id},
                    "conditionResult": True,
                }
            ],
        }

        response = self.get_error_response(
            self.organization.slug, raw_data=self.valid_workflow, status_code=400
        )
        assert "not part of the organization" in str(response.data).lower()

    @mock.patch(
        "sentry.notifications.notification_action.registry.action_validator_registry.get",
        return_value=MockActionValidatorTranslator,
    )
    def test_create_workflow__with_actions(self, mock_action_validator: mock.MagicMock) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": self.basic_condition,
                "actions": [
                    {
                        "type": Action.Type.SLACK,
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
        ]

        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(new_workflow)

    @mock.patch(
        "sentry.notifications.notification_action.registry.action_validator_registry.get",
        return_value=MockActionValidatorTranslator,
    )
    def test_create_workflow__with_fallthrough_type_action(
        self, mock_action_validator: mock.MagicMock
    ) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": self.basic_condition,
                "actions": [
                    {
                        "type": Action.Type.EMAIL,
                        "config": {
                            "targetType": "issue_owners",
                        },
                        "data": {"fallthroughType": "ActiveMembers"},
                    },
                ],
            }
        ]

        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(new_workflow)

    @responses.activate
    def test_create_workflow_with_sentry_app_action(self) -> None:
        """
        Test that you can add a sentry app with settings
        (e.g. a sentry app that makes a ticket in some 3rd party system as opposed to one without settings)
        """
        responses.add(
            method=responses.POST,
            url="https://example.com/sentry/alert-rule",
            status=200,
        )
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": self.basic_condition,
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
            self.organization.slug,
            raw_data=self.valid_workflow,
        )
        updated_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(updated_workflow)

    @responses.activate
    def test_create_sentry_app_action_missing_settings(self) -> None:
        """
        Test that if you forget to pass settings to your sentry app action it will fail and tell you why.
        Settings are only required if the sentry app schema is not an empty dict
        """
        responses.add(
            method=responses.POST,
            url="https://example.com/sentry/alert-rule",
            status=200,
        )

        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": self.basic_condition,
                "actions": [
                    {
                        "config": {
                            "targetIdentifier": str(self.sentry_app.id),
                            "targetType": ActionType.SENTRY_APP,
                        },
                        "data": {},
                        "type": Action.Type.SENTRY_APP,
                    },
                ],
            }
        ]
        response = self.get_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 400
        assert "'settings' is a required property" in str(response.data).lower()

    @responses.activate
    def test_create_sentry_app_action_no_settings(self) -> None:
        """
        Test that if you are creating a sentry app action for a sentry app that has no schema it works as expected when settings are not passed
        because settings are not expected
        """
        sentry_app = self.create_sentry_app(
            name="Moo Deng's Wind Sentry App",
            organization=self.organization,
            is_alertable=True,
        )
        self.create_sentry_app_installation(slug=sentry_app.slug, organization=self.organization)

        responses.add(
            method=responses.POST,
            url="https://example.com/sentry/alert-rule",
            status=200,
        )

        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "any",
                "conditions": self.basic_condition,
                "actions": [
                    {
                        "config": {
                            "targetIdentifier": str(sentry_app.id),
                            "targetType": ActionType.SENTRY_APP,
                        },
                        "data": {},
                        "type": Action.Type.SENTRY_APP,
                    },
                ],
            }
        ]
        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )
        updated_workflow = Workflow.objects.get(id=response.data["id"])
        assert response.data == serialize(updated_workflow)

    def test_create_invalid_workflow(self) -> None:
        self.valid_workflow["name"] = ""
        response = self.get_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 400

    def test_create_workflow__invalid_triggers(self) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "some",
            "conditions": [
                {
                    "comparison": 1,
                    "conditionResult": True,
                }
            ],
        }

        response = self.get_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 400

    def test_create_workflow__invalid_actions(self) -> None:
        self.valid_workflow["actionFilters"] = [
            {
                "logicType": "some",
                "conditions": [
                    {
                        "comparison": 1,
                        "conditionResult": True,
                    }
                ],
                "actions": [
                    {
                        "type": Action.Type.SLACK,
                        "config": {},
                        "data": {},
                    },
                ],
            }
        ]

        response = self.get_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 400

    @mock.patch("sentry.workflow_engine.endpoints.validators.utils.create_audit_entry")
    def test_create_workflow_with_detector_ids(self, mock_audit: mock.MagicMock) -> None:
        detector_1 = self.create_detector()
        detector_2 = self.create_detector()

        workflow_data = {
            **self.valid_workflow,
            "detectorIds": [detector_1.id, detector_2.id],
        }

        response = self.get_success_response(
            self.organization.slug,
            raw_data=workflow_data,
        )

        assert response.status_code == 201

        created_detector_workflows = DetectorWorkflow.objects.filter(
            workflow_id=response.data["id"]
        )
        assert created_detector_workflows.count() == 2

        assert mock_audit.call_count == 2
        detector_workflow_audit_calls = [
            call
            for call in mock_audit.call_args_list
            if call.kwargs.get("event") == audit_log.get_event_id("DETECTOR_WORKFLOW_ADD")
        ]
        assert len(detector_workflow_audit_calls) == 2

    def test_team_admin_can_create_project_scoped_workflow(self) -> None:
        detector = self.create_detector(project=self.project)
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.team_admin_user)

        response = self.get_success_response(
            self.organization.slug,
            raw_data={**self.valid_workflow, "detectorIds": [detector.id]},
        )

        assert response.status_code == 201
        assert DetectorWorkflow.objects.filter(
            workflow_id=response.data["id"], detector=detector
        ).exists()

    def test_team_contributor_cannot_create_project_scoped_workflow(self) -> None:
        detector = self.create_detector(project=self.project)
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.member_user)

        self._assert_create_rejected_without_writes({"detectorIds": [detector.id]})

    def test_team_admin_cannot_create_workflow_for_another_teams_detector(self) -> None:
        other_team = self.create_team(organization=self.organization)
        other_project = self.create_project(
            organization=self.organization,
            teams=[other_team],
        )
        detector = self.create_detector(project=other_project)
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.team_admin_user)

        self._assert_create_rejected_without_writes({"detectorIds": [detector.id]})

    def test_team_admin_cannot_create_workflow_with_mixed_project_access(self) -> None:
        accessible_detector = self.create_detector(project=self.project)
        other_team = self.create_team(organization=self.organization)
        other_project = self.create_project(
            organization=self.organization,
            teams=[other_team],
        )
        inaccessible_detector = self.create_detector(project=other_project)
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.team_admin_user)

        self._assert_create_rejected_without_writes(
            {"detectorIds": [accessible_detector.id, inaccessible_detector.id]}
        )

    def test_team_admin_cannot_create_detached_workflow(self) -> None:
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.team_admin_user)

        self._assert_create_rejected_without_writes({})

    def test_team_admin_cannot_create_workflow_with_cross_organization_detector(self) -> None:
        other_organization = self.create_organization()
        other_project = self.create_project(organization=other_organization)
        detector = self.create_detector(project=other_project)
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.team_admin_user)

        self._assert_create_rejected_without_writes({"detectorIds": [detector.id]}, status_code=400)

    def test_organization_alert_writer_can_create_detached_workflow(self) -> None:
        self.organization.update_option("sentry:alerts_member_write", True)
        self.login_as(user=self.member_user)

        response = self.get_success_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
        )

        assert response.status_code == 201
        assert not DetectorWorkflow.objects.filter(workflow_id=response.data["id"]).exists()

    @mock.patch("sentry.workflow_engine.endpoints.validators.utils.create_audit_entry")
    def test_create_workflow_connected_to_error_detector(self, mock_audit: mock.MagicMock) -> None:
        """
        Tests that a member can create workflows with connections to a system-created detector
        """
        error_detector = self.create_detector(project=self.project, type=ErrorGroupType.slug)
        workflow_data = {**self.valid_workflow, "detectorIds": [error_detector.id]}

        self.login_as(user=self.member_user)

        response = self.get_success_response(
            self.organization.slug,
            raw_data=workflow_data,
        )

        assert response.status_code == 201

        created_detector_workflows = DetectorWorkflow.objects.filter(
            workflow_id=response.data["id"]
        )
        assert created_detector_workflows.count() == 1
        assert created_detector_workflows.get().detector_id == error_detector.id

        detector_workflow_audit_calls = [
            call
            for call in mock_audit.call_args_list
            if call.kwargs.get("event") == audit_log.get_event_id("DETECTOR_WORKFLOW_ADD")
        ]
        assert len(detector_workflow_audit_calls) == 1

    def test_create_workflow_with_all_projects_detector(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        workflow_data = {**self.valid_workflow, "detectorIds": [all_projects_detector.id]}

        self.login_as(user=self.user)

        response = self.get_success_response(
            self.organization.slug,
            raw_data=workflow_data,
        )

        assert response.status_code == 201

        created_detector_workflows = DetectorWorkflow.objects.filter(
            workflow_id=response.data["id"]
        )
        assert created_detector_workflows.count() == 1
        assert created_detector_workflows.get().detector_id == all_projects_detector.id

    def test_create_workflow_with_all_projects_detector_requires_org_write(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)

        self.organization.update_option("sentry:alerts_member_write", True)
        self.login_as(user=self.member_user)

        self._assert_create_rejected_without_writes({"detectorIds": [all_projects_detector.id]})

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_project_scoped_workflow_agent_token_advertises_alerts_write_and_retries(self) -> None:
        detector = self.create_detector(project=self.project)
        workflow_data = {**self.valid_workflow, "detectorIds": [detector.id]}

        with self.feature(agent_token.FEATURE_FLAG):
            response = self._create_agent_client(self.user.id, ["org:read"]).post(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data=workflow_data,
                format="json",
            )

            retry_response = self._create_agent_client(self.user.id, ["alerts:write"]).post(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data=workflow_data,
                format="json",
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"]
            == 'Bearer error="insufficient_scope", scope="alerts:write"'
        )
        assert retry_response.status_code == 201, retry_response.content
        assert DetectorWorkflow.objects.filter(
            workflow_id=retry_response.data["id"], detector=detector
        ).exists()

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_team_admin_agent_token_advertises_project_alerts_write(self) -> None:
        detector = self.create_detector(project=self.project)
        self.organization.update_option("sentry:alerts_member_write", False)
        workflow_data = {**self.valid_workflow, "detectorIds": [detector.id]}

        with self.feature([agent_token.FEATURE_FLAG, "organizations:team-roles"]):
            response = self._create_agent_client(self.team_admin_user.id, ["org:read"]).post(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data=workflow_data,
                format="json",
            )
            retry_response = self._create_agent_client(
                self.team_admin_user.id, ["org:read", "alerts:write"]
            ).post(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data=workflow_data,
                format="json",
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"]
            == 'Bearer error="insufficient_scope", scope="alerts:write"'
        )
        assert retry_response.status_code == 201, retry_response.content
        assert DetectorWorkflow.objects.filter(
            workflow_id=retry_response.data["id"], detector=detector
        ).exists()

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_does_not_advertise_scope_for_inaccessible_project(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        inaccessible_project = self.create_project(
            organization=self.organization,
            teams=[self.create_team(organization=self.organization)],
        )
        detector = self.create_detector(project=inaccessible_project)

        with self.feature([agent_token.FEATURE_FLAG, "organizations:team-roles"]):
            response = self._create_agent_client(self.team_admin_user.id, ["org:read"]).post(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data={**self.valid_workflow, "detectorIds": [detector.id]},
                format="json",
            )

        assert response.status_code == 403, response.content
        assert "insufficient_scope" not in response.get("WWW-Authenticate", "")

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_all_projects_workflow_agent_token_advertises_org_write(self) -> None:
        detector = ensure_default_all_projects_detector(self.organization.id)

        with self.feature(agent_token.FEATURE_FLAG):
            response = self._create_agent_client(self.user.id, ["org:read"]).post(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data={**self.valid_workflow, "detectorIds": [detector.id]},
                format="json",
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="org:write"'
        )

    def test_create_workflow_with_invalid_detector_ids(self) -> None:
        workflow_data = {
            **self.valid_workflow,
            "detectorIds": [999999],  # doesn't exist
        }

        response = self.get_error_response(
            self.organization.slug,
            raw_data=workflow_data,
            status_code=400,
        )
        assert "detectors do not exist" in str(response.data).lower()

        assert Workflow.objects.count() == 0

    def test_create_workflow_with_inaccessible_project_detector(self) -> None:
        """
        Test that users cannot connect detectors from projects they don't have access to.
        Even with alerts:write enabled org-wide, users must have project-level access
        to connect a detector to a workflow.
        """
        self.organization.update_option("sentry:alerts_member_write", True)
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        self.login_as(user=self.member_user)

        # other_detector is a part of a project which the member does not have access to
        other_detector = self.create_detector(
            project=self.create_project(organization=self.organization, teams=[]),
            created_by_id=self.user.id,
        )

        workflow_data = {
            **self.valid_workflow,
            "detectorIds": [other_detector.id],
            "name": "inaccessible project",
        }

        self.get_error_response(
            self.organization.slug,
            raw_data=workflow_data,
            status_code=403,
        )

        # Verify no detector-workflow connections were created
        created_detector_workflows = DetectorWorkflow.objects.all()
        assert created_detector_workflows.count() == 0
        assert Workflow.objects.filter(name=workflow_data["name"]).count() == 0

    def test_create_workflow_with_accessible_project_detector(self) -> None:
        """
        Test that users CAN connect detectors from projects they have access to.
        """
        self.organization.update_option("sentry:alerts_member_write", True)
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        self.login_as(user=self.member_user)

        # Create a detector in a project the member HAS access to (via their team)
        accessible_detector = self.create_detector(
            project=self.project,  # member_user has access via self.team
            created_by_id=self.user.id,
        )

        workflow_data = {
            **self.valid_workflow,
            "detectorIds": [accessible_detector.id],
        }

        self.get_success_response(
            self.organization.slug,
            raw_data=workflow_data,
        )

        # Verify detector-workflow connection was created
        created_detector_workflows = DetectorWorkflow.objects.all()
        assert created_detector_workflows.count() == 1

    def test_cannot_create_workflow_without_alerts_write(self) -> None:
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.member_user)

        self.get_error_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
            status_code=403,
        )

    def test_create_trigger_condition_from_different_organization(self) -> None:
        """Test that conditionGroupId in trigger conditions cannot reference another org's group"""
        other_org = self.create_organization()
        other_dcg = DataConditionGroup.objects.create(
            organization=other_org,
            logic_type=DataConditionGroup.Type.ALL,
        )
        original_condition_count = other_dcg.conditions.count()

        data = {
            **self.valid_workflow,
            "triggers": {
                "logicType": "any-short",
                "conditions": [
                    {
                        "conditionGroupId": other_dcg.id,
                        "type": "first_seen_event",
                        "comparison": True,
                        "conditionResult": True,
                    }
                ],
            },
        }

        response = self.get_success_response(
            self.organization.slug,
            raw_data=data,
            status_code=201,
        )

        # Workflow should be created successfully, but the conditionGroupId should be ignored
        new_workflow = Workflow.objects.get(id=response.data["id"])
        assert new_workflow.when_condition_group is not None
        assert new_workflow.when_condition_group.organization_id == self.organization.id

        # Verify the other org's condition group was not modified
        other_dcg.refresh_from_db()
        assert other_dcg.conditions.count() == original_condition_count

    def test_create_action_filter_condition_from_different_organization(self) -> None:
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

        response = self.get_success_response(
            self.organization.slug,
            raw_data=data,
            status_code=201,
        )

        # Workflow should be created successfully, but the conditionGroupId should be ignored
        new_workflow = Workflow.objects.get(id=response.data["id"])
        action_filter_dcgs = new_workflow.workflowdataconditiongroup_set.all()
        for dcg_wrapper in action_filter_dcgs:
            assert dcg_wrapper.condition_group.organization_id == self.organization.id

        # Verify the other org's condition group was not modified
        other_dcg.refresh_from_db()
        assert other_dcg.conditions.count() == original_condition_count

    @mock.patch(
        "sentry.notifications.notification_action.registry.action_validator_registry.get",
        return_value=MockActionValidatorTranslator,
    )
    def test_create_workflow__activity_trigger_rejects_unsupported_action(
        self, mock_action_validator: mock.MagicMock
    ) -> None:
        self.valid_workflow["triggers"] = {
            "logicType": "any",
            "conditions": [
                {
                    "type": Condition.SEER_ACTIVITY_TRIGGER,
                    "comparison": ["rca_completed"],
                    "conditionResult": True,
                }
            ],
        }
        self.valid_workflow["actionFilters"] = [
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
        ]

        response = self.get_error_response(
            self.organization.slug,
            raw_data=self.valid_workflow,
            status_code=400,
        )
        assert "not supported for activity triggers" in str(response.data)


@cell_silo_test
class OrganizationWorkflowPutTest(OrganizationWorkflowAPITestCase):
    method = "PUT"

    def setUp(self) -> None:
        super().setUp()
        self.workflow = self.create_workflow(
            organization_id=self.organization.id, name="Test Workflow", enabled=False
        )
        self.workflow_two = self.create_workflow(
            organization_id=self.organization.id, name="Another Workflow", enabled=False
        )
        self.workflow_three = self.create_workflow(
            organization_id=self.organization.id, name="Third Workflow", enabled=False
        )

    def _create_alerts_write_agent_client(self) -> APIClient:
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["alerts:write"],
            session_id="workflow-update",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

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
            qs_params={"id": str(self.workflow.id)},
            raw_data={"enabled": True},
        )

        self.workflow.refresh_from_db()
        assert self.workflow.enabled is True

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
            qs_params={"id": str(self.workflow.id)},
            raw_data={"enabled": True},
            status_code=403,
        )

        self.workflow.refresh_from_db()
        assert self.workflow.enabled is False

    def test_team_admin_project_filter_excludes_detached_workflows(self) -> None:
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
            qs_params={"project": str(self.project.id)},
            raw_data={"enabled": True},
        )

        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        self.workflow_three.refresh_from_db()
        assert self.workflow.enabled is True
        assert self.workflow_two.enabled is False
        assert self.workflow_three.enabled is False

    def test_team_admin_cannot_partially_update_mixed_scope_workflows(self) -> None:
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

        self.get_error_response(
            self.organization.slug,
            qs_params=[
                ("id", str(self.workflow.id)),
                ("id", str(self.workflow_two.id)),
            ],
            raw_data={"enabled": True},
            status_code=403,
        )

        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        assert self.workflow.enabled is False
        assert self.workflow_two.enabled is False

    def test_bulk_enable_workflows_by_ids_success(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(self.workflow.id)), ("id", str(self.workflow_two.id))],
            raw_data={"enabled": True},
        )

        # Verify workflows were enabled
        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        assert self.workflow.enabled is True
        assert self.workflow_two.enabled is True

        # Verify response contains updated workflows
        assert len(response.data) == 2
        workflow_ids = {w["id"] for w in response.data}
        assert workflow_ids == {str(self.workflow.id), str(self.workflow_two.id)}
        assert all(w["enabled"] for w in response.data)

        # Verify third workflow is unaffected
        self.workflow_three.refresh_from_db()
        assert self.workflow_three.enabled is False

    def test_bulk_enable_workflows_by_ids_including_all_projects(self) -> None:
        all_projects_workflow = self.create_workflow(
            organization_id=self.organization.id, enabled=False
        )
        self.create_detector_workflow(
            workflow=all_projects_workflow,
            detector=ensure_default_all_projects_detector(self.organization.id),
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params=[
                ("id", str(self.workflow.id)),
                ("id", str(all_projects_workflow.id)),
            ],
            raw_data={"enabled": True},
        )

        self.workflow.refresh_from_db()
        all_projects_workflow.refresh_from_db()
        assert self.workflow.enabled is True
        assert all_projects_workflow.enabled is True
        assert {workflow["id"] for workflow in response.data} == {
            str(self.workflow.id),
            str(all_projects_workflow.id),
        }

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_can_update_ordinary_workflow_when_all_projects_workflow_exists(
        self,
    ) -> None:
        all_projects_workflow = self.create_workflow(organization_id=self.organization.id)
        self.create_detector_workflow(
            workflow=all_projects_workflow,
            detector=ensure_default_all_projects_detector(self.organization.id),
        )
        client = self._create_alerts_write_agent_client()

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data={"enabled": True},
                format="json",
                query_params={"id": str(self.workflow.id)},
            )

        assert response.status_code == 200, response.content
        self.workflow.refresh_from_db()
        assert self.workflow.enabled is True

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_can_update_by_project_when_all_projects_workflow_exists(self) -> None:
        self.create_detector_workflow(
            workflow=self.workflow,
            detector=self.create_detector(project=self.project),
        )
        all_projects_workflow = self.create_workflow(
            organization_id=self.organization.id, enabled=False
        )
        self.create_detector_workflow(
            workflow=all_projects_workflow,
            detector=ensure_default_all_projects_detector(self.organization.id),
        )
        client = self._create_alerts_write_agent_client()

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data={"enabled": True},
                format="json",
                query_params={"project": str(self.project.id)},
            )

        assert response.status_code == 200, response.content
        self.workflow.refresh_from_db()
        all_projects_workflow.refresh_from_db()
        assert self.workflow.enabled is True
        assert all_projects_workflow.enabled is False

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_can_update_all_accessible_when_all_projects_workflow_exists(self) -> None:
        all_projects_workflow = self.create_workflow(
            organization_id=self.organization.id, enabled=False
        )
        self.create_detector_workflow(
            workflow=all_projects_workflow,
            detector=ensure_default_all_projects_detector(self.organization.id),
        )
        client = self._create_alerts_write_agent_client()

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data={"enabled": True},
                format="json",
                query_params={"projectSlug": "$all"},
            )

        assert response.status_code == 200, response.content
        self.workflow.refresh_from_db()
        all_projects_workflow.refresh_from_db()
        assert self.workflow.enabled is True
        assert all_projects_workflow.enabled is False

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_all_projects_workflow_agent_token_advertises_org_write(self) -> None:
        all_projects_workflow = self.create_workflow(
            organization_id=self.organization.id, enabled=False
        )
        self.create_detector_workflow(
            workflow=all_projects_workflow,
            detector=ensure_default_all_projects_detector(self.organization.id),
        )
        client = self._create_alerts_write_agent_client()

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.put(
                f"/api/0/organizations/{self.organization.slug}/workflows/",
                data={"enabled": True},
                format="json",
                query_params={"id": str(all_projects_workflow.id)},
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="org:write"'
        )

    def test_bulk_enable_all_projects_slug_sentinel_includes_detached_workflows(self) -> None:
        self.create_detector_workflow(
            workflow=self.workflow, detector=self.create_detector(project=self.project)
        )
        all_projects_workflow = self.create_workflow(
            organization_id=self.organization.id, enabled=False
        )
        self.create_detector_workflow(
            workflow=all_projects_workflow,
            detector=ensure_default_all_projects_detector(self.organization.id),
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"projectSlug": "$all"},
            raw_data={"enabled": True},
        )

        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        self.workflow_three.refresh_from_db()
        all_projects_workflow.refresh_from_db()
        assert self.workflow.enabled is True
        assert self.workflow_two.enabled is True
        assert self.workflow_three.enabled is True
        assert all_projects_workflow.enabled is True
        assert {workflow["id"] for workflow in response.data} == {
            str(self.workflow.id),
            str(self.workflow_two.id),
            str(self.workflow_three.id),
            str(all_projects_workflow.id),
        }

    def test_bulk_disable_workflows_by_ids_success(self) -> None:
        self.workflow.update(enabled=True)
        self.workflow_two.update(enabled=True)
        self.workflow_three.update(enabled=True)

        response = self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(self.workflow.id)), ("id", str(self.workflow_two.id))],
            raw_data={"enabled": False},
        )

        # Verify workflows were disabled
        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        assert self.workflow.enabled is False
        assert self.workflow_two.enabled is False

        # Verify response contains updated workflows
        assert len(response.data) == 2
        assert all(not w["enabled"] for w in response.data)

        # Verify third workflow is unaffected
        self.workflow_three.refresh_from_db()
        assert self.workflow_three.enabled is True

    def test_bulk_enable_workflows_by_query_success(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": "-1", "query": "test"},
            raw_data={"enabled": True},
        )

        # Verify workflow was enabled
        self.workflow.refresh_from_db()
        assert self.workflow.enabled is True

        # Verify response contains updated workflow
        assert len(response.data) == 1
        assert response.data[0]["enabled"] is True
        assert response.data[0]["name"] == self.workflow.name

        # Other workflows should be unaffected
        self.workflow_two.refresh_from_db()
        self.workflow_three.refresh_from_db()
        assert self.workflow_two.enabled is False
        assert self.workflow_three.enabled is False

    def test_bulk_update_workflows_no_parameters_error(self) -> None:
        """Test error when no filtering parameters are provided"""
        response = self.get_error_response(
            self.organization.slug,
            raw_data={"enabled": True},
            status_code=400,
        )

        assert "At least one of 'id', 'query', 'project', or 'projectSlug' must be provided" in str(
            response.data["detail"]
        )

        # Verify no workflows were affected
        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        self.workflow_three.refresh_from_db()
        assert self.workflow.enabled is False
        assert self.workflow_two.enabled is False
        assert self.workflow_three.enabled is False

    def test_bulk_update_workflows_missing_enabled_field_error(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(self.workflow.id)},
            raw_data={},
            status_code=400,
        )

        assert "This field is required." in str(response.data["enabled"])

        # Verify workflow was not updated
        self.workflow.refresh_from_db()
        assert self.workflow.enabled is False

    def test_bulk_update_no_matching_workflows(self) -> None:
        # Test with non-existent ID
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": "999999"},
            raw_data={"enabled": True},
            status_code=200,
        )
        assert "No workflows found" in str(response.data["detail"])

        # Test with non-matching query
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"query": "nonexistent-workflow-name"},
            raw_data={"enabled": True},
            status_code=200,
        )
        assert "No workflows found" in str(response.data["detail"])

        # Verify no workflows were affected
        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        self.workflow_three.refresh_from_db()
        assert self.workflow.enabled is False
        assert self.workflow_two.enabled is False
        assert self.workflow_three.enabled is False

    def test_bulk_update_by_query_skips_type_closed_for_put(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id,
            name="Inbox Workflow",
            enabled=False,
            type=WorkflowType.INBOX,
        )

        with override_workflow_api_availability(
            WorkflowType.INBOX,
            {**WorkflowSettings.DEFAULT_API_AVAILABILITY, WorkflowEngineAPIOperation.PUT: False},
        ):
            self.get_success_response(
                self.organization.slug,
                qs_params={"project": "-1", "query": "Workflow"},
                raw_data={"enabled": True},
            )

        inbox_workflow.refresh_from_db()

        self.workflow.refresh_from_db()

        assert inbox_workflow.enabled is False

        assert self.workflow.enabled is True

    def test_bulk_update_by_id_skips_type_closed_for_put(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id,
            name="Inbox Workflow",
            enabled=False,
            type=WorkflowType.INBOX,
        )

        with override_workflow_api_availability(
            WorkflowType.INBOX,
            {**WorkflowSettings.DEFAULT_API_AVAILABILITY, WorkflowEngineAPIOperation.PUT: False},
        ):
            response = self.get_success_response(
                self.organization.slug,
                qs_params={"id": str(inbox_workflow.id)},
                raw_data={"enabled": True},
            )

        assert response.data == {"detail": "No workflows found."}

        inbox_workflow.refresh_from_db()

        assert inbox_workflow.enabled is False

    def test_bulk_update_by_query_updates_type_open_for_put(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id,
            name="Inbox Workflow",
            enabled=False,
            type=WorkflowType.INBOX,
        )

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            self.get_success_response(
                self.organization.slug,
                qs_params={"project": "-1", "query": "Workflow"},
                raw_data={"enabled": True},
            )

        inbox_workflow.refresh_from_db()

        assert inbox_workflow.enabled is True


@cell_silo_test
class OrganizationWorkflowDeleteTest(OrganizationWorkflowAPITestCase):
    method = "DELETE"

    def assert_unaffected_workflows(self, workflows: Sequence[Workflow]) -> None:
        for workflow in workflows:
            workflow.refresh_from_db()
            assert Workflow.objects.get(id=workflow.id).status != ObjectStatus.PENDING_DELETION

    def setUp(self) -> None:
        super().setUp()
        self.workflow = self.create_workflow(
            organization_id=self.organization.id, name="Test Workflow"
        )
        self.workflow_two = self.create_workflow(
            organization_id=self.organization.id, name="Another Workflow"
        )
        self.workflow_three = self.create_workflow(
            organization_id=self.organization.id, name="Third Workflow"
        )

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
            self.get_success_response(
                self.organization.slug,
                qs_params={"id": str(self.workflow.id)},
                status_code=204,
            )

        self.workflow.refresh_from_db()
        assert self.workflow.status == ObjectStatus.PENDING_DELETION

    def test_team_admin_project_filter_excludes_detached_workflows(self) -> None:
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
            self.get_success_response(
                self.organization.slug,
                qs_params={"project": str(self.project.id)},
                status_code=204,
            )

        self.workflow.refresh_from_db()
        assert self.workflow.status == ObjectStatus.PENDING_DELETION
        self.assert_unaffected_workflows([self.workflow_two, self.workflow_three])

    def test_team_admin_cannot_partially_delete_mixed_scope_workflows(self) -> None:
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

        self.get_error_response(
            self.organization.slug,
            qs_params=[
                ("id", str(self.workflow.id)),
                ("id", str(self.workflow_two.id)),
            ],
            status_code=403,
        )

        self.assert_unaffected_workflows([self.workflow, self.workflow_two])

    def test_delete_workflows_by_ids_success(self) -> None:
        """Test successful deletion of workflows by specific IDs"""
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params=[("id", str(self.workflow.id)), ("id", str(self.workflow_two.id))],
                status_code=204,
            )

        # Ensure the workflows are scheduled for deletion
        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        assert self.workflow.status == ObjectStatus.PENDING_DELETION
        assert self.workflow_two.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow.id,
        ).exists()
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow_two.id,
        ).exists()

        # Delete the workflows
        with self.tasks():
            run_scheduled_deletions()

        # Ensure workflows are removed
        assert not Workflow.objects.filter(id=self.workflow.id).exists()
        assert not Workflow.objects.filter(id=self.workflow_two.id).exists()

        # Verify third workflow is unaffected
        self.assert_unaffected_workflows([self.workflow_three])

    def test_delete_workflows_by_query_success(self) -> None:
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={"project": "-1", "query": "test"},
                status_code=204,
            )

        # Ensure the workflow is scheduled for deletion
        self.workflow.refresh_from_db()
        assert self.workflow.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow.id,
        ).exists()

        # Delete the workflows
        with self.tasks():
            run_scheduled_deletions()

        # Ensure workflow is removed
        assert not Workflow.objects.filter(id=self.workflow.id).exists()

        # Other workflows should be unaffected
        self.assert_unaffected_workflows([self.workflow_two, self.workflow_three])

    def test_delete_workflows_by_project_success(self) -> None:
        # Create detectors and link workflows to projects
        detector_1 = self.create_detector(project=self.project)
        detector_2 = self.create_detector(project=self.project)
        other_project = self.create_project(organization=self.organization)
        detector_3 = self.create_detector(project=other_project)

        self.create_detector_workflow(workflow=self.workflow, detector=detector_1)
        self.create_detector_workflow(workflow=self.workflow_two, detector=detector_2)
        self.create_detector_workflow(workflow=self.workflow_three, detector=detector_3)

        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={"project": str(self.project.id)},
                status_code=204,
            )

        # Ensure the workflows are scheduled for deletion
        self.workflow.refresh_from_db()
        self.workflow_two.refresh_from_db()
        assert self.workflow.status == ObjectStatus.PENDING_DELETION
        assert self.workflow_two.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow.id,
        ).exists()
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow_two.id,
        ).exists()

        # Delete the workflows
        with self.tasks():
            run_scheduled_deletions()

        # Ensure workflows are removed
        assert not Workflow.objects.filter(id=self.workflow.id).exists()
        assert not Workflow.objects.filter(id=self.workflow_two.id).exists()

        # Workflow linked to other project should be unaffected
        self.assert_unaffected_workflows([self.workflow_three])

    def test_delete_workflows_no_parameters_error(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
        )

        assert "At least one of 'id', 'query', 'project', or 'projectSlug' must be provided" in str(
            response.data["detail"]
        )

        # Verify no workflows were affected
        self.assert_unaffected_workflows([self.workflow, self.workflow_two, self.workflow_three])

    def test_delete_no_matching_workflows(self) -> None:
        # Test deleting workflows with non-existent ID
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": "999999"},
            status_code=200,
        )
        assert "No workflows found" in str(response.data["detail"])

        # Verify no workflows were affected
        self.assert_unaffected_workflows([self.workflow, self.workflow_two, self.workflow_three])

        # Test deleting workflows with non-matching query
        self.get_success_response(
            self.organization.slug,
            qs_params={"query": "nonexistent-workflow-name"},
            status_code=200,
        )
        assert "No workflows found" in str(response.data["detail"])

        # Verify no workflows were affected
        self.assert_unaffected_workflows([self.workflow, self.workflow_two, self.workflow_three])

    def test_delete_workflows_invalid_id_format(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": "not-a-number"},
            status_code=400,
        )

        assert "id" in response.data
        assert "not a valid integer id" in str(response.data["id"])

    def test_delete_workflows_filtering_ignored_with_ids(self) -> None:
        # Link workflow to project via detector
        detector = self.create_detector(project=self.project)
        self.create_detector_workflow(workflow=self.workflow, detector=detector)

        # Other filters should be ignored when specific IDs are provided
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={
                    "id": str(self.workflow_two.id),
                    "project": str(self.project.id),
                },
                status_code=204,
            )

        # Ensure the workflow is scheduled for deletion
        self.workflow_two.refresh_from_db()
        assert self.workflow_two.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.workflow_two.id,
        ).exists()

        # Delete the workflows
        with self.tasks():
            run_scheduled_deletions()

        # Ensure workflow is removed
        assert not Workflow.objects.filter(id=self.workflow_two.id).exists()

        # Other workflows should be unaffected
        self.assert_unaffected_workflows([self.workflow, self.workflow_three])

    def test_delete_workflows_audit_entry(self) -> None:
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={"id": str(self.workflow.id)},
                status_code=204,
            )

        assert_org_audit_log_exists(
            organization=self.organization,
            event=audit_log.get_event_id("WORKFLOW_REMOVE"),
            target_object=self.workflow.id,
            actor=self.user,
        )

    def test_bulk_delete_by_id_skips_type_closed_for_delete(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, name="Inbox Workflow", type=WorkflowType.INBOX
        )

        with override_workflow_api_availability(
            WorkflowType.INBOX,
            {**WorkflowSettings.DEFAULT_API_AVAILABILITY, WorkflowEngineAPIOperation.DELETE: False},
        ):
            response = self.get_success_response(
                self.organization.slug, qs_params={"id": str(inbox_workflow.id)}, status_code=200
            )

        assert response.data == {"detail": "No workflows found."}

        self.assert_unaffected_workflows([inbox_workflow])

    def test_bulk_delete_by_query_skips_type_closed_for_delete(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, name="Inbox Workflow", type=WorkflowType.INBOX
        )

        with (
            override_workflow_api_availability(
                WorkflowType.INBOX,
                {
                    **WorkflowSettings.DEFAULT_API_AVAILABILITY,
                    WorkflowEngineAPIOperation.DELETE: False,
                },
            ),
            outbox_runner(),
        ):
            self.get_success_response(
                self.organization.slug,
                qs_params={"project": "-1", "query": "Workflow"},
                status_code=204,
            )

        self.assert_unaffected_workflows([inbox_workflow])

        self.workflow.refresh_from_db()

        assert self.workflow.status == ObjectStatus.PENDING_DELETION


@cell_silo_test
class OrganizationWorkflowProjectAccessTest(
    OrganizationWorkflowAPITestCase, ProjectAccessTestMixin
):
    """
    Security tests to verify that project filtering is properly enforced.

    These tests ensure that users cannot access workflows connected to projects
    they don't have access to, even when specifying workflow IDs directly.
    This is a regression test for an IDOR vulnerability.
    """

    def setUp(self) -> None:
        super().setUp()
        self.setup_project_access_test_data()

    def test_get_cannot_access_workflows_from_inaccessible_projects_by_id(self) -> None:
        """
        Test that users cannot GET workflows connected to projects they don't have access to,
        even when specifying the workflow ID directly.
        """
        self.login_as(self.limited_user)

        # User should NOT be able to get the other workflow by ID
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.other_workflow.id)},
        )
        # The workflow should not be in the results
        assert len(response.data) == 0

    def test_get_can_access_workflows_from_accessible_projects_by_id(self) -> None:
        """
        Test that users CAN GET workflows connected to projects they have access to.
        """
        self.login_as(self.limited_user)

        # User SHOULD be able to get their own workflow by ID
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.user_workflow.id)},
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.user_workflow.id)

    def test_get_can_access_unattached_workflows_by_id(self) -> None:
        """
        Test that users can access workflows with no detector connections (org-level workflows).
        """
        self.login_as(self.limited_user)

        # User SHOULD be able to get unattached workflows
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.unattached_workflow.id)},
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.unattached_workflow.id)

    def test_get_filters_workflows_by_project_access(self) -> None:
        """
        Test that listing workflows only returns those connected to accessible projects.
        """
        self.login_as(self.limited_user)

        # List all workflows - should only see user's workflow and unattached workflow
        response = self.get_success_response(self.organization.slug, qs_params={"project": "-1"})
        workflow_ids = {w["id"] for w in response.data}

        assert str(self.user_workflow.id) in workflow_ids
        assert str(self.unattached_workflow.id) in workflow_ids
        assert str(self.other_workflow.id) not in workflow_ids

    def test_get_user_with_no_project_access_only_sees_org_level_workflows(self) -> None:
        """
        Regression test: Users with org-level permissions but NO project access
        (e.g., org member not on any teams with open membership disabled) should
        only see org-level workflows (those with no detector connections).

        Previously, when get_projects() returned an empty list, the project filter
        was skipped entirely due to `if projects:` being falsy, which exposed
        all workflows including those connected to projects the user shouldn't access.
        """
        # Create a user who is a member of the org but NOT on any team
        no_access_user = self.create_user(is_superuser=False)
        self.create_member(
            user=no_access_user,
            organization=self.organization,
            role="member",
            teams=[],  # No team membership = no project access
        )

        self.login_as(no_access_user)

        # List all workflows - should ONLY see the unattached workflow
        response = self.get_success_response(self.organization.slug, qs_params={"project": "-1"})
        workflow_ids = {w["id"] for w in response.data}

        # User should NOT see workflows connected to projects (even by listing all)
        assert str(self.user_workflow.id) not in workflow_ids
        assert str(self.other_workflow.id) not in workflow_ids
        # User SHOULD see org-level workflows with no detector connections
        assert str(self.unattached_workflow.id) in workflow_ids


@cell_silo_test
class OrganizationWorkflowPutProjectAccessTest(
    OrganizationWorkflowAPITestCase, ProjectAccessTestMixin
):
    """
    Security tests for PUT endpoint project access filtering.
    """

    method = "PUT"

    def setUp(self) -> None:
        super().setUp()
        self.setup_project_access_test_data()
        # Set workflows to disabled for PUT tests
        self.user_workflow.enabled = False
        self.user_workflow.save()
        self.other_workflow.enabled = False
        self.other_workflow.save()

    def test_put_cannot_modify_workflows_from_inaccessible_projects(self) -> None:
        """
        Test that users cannot PUT (modify) workflows connected to projects they don't have
        access to, even when specifying the workflow ID directly.
        This is a regression test for an IDOR vulnerability.
        """
        self.login_as(self.limited_user)

        # User should NOT be able to modify the other workflow
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.other_workflow.id)},
            raw_data={"enabled": True},
        )
        # Should return "No workflows found" because the workflow was filtered out
        assert "No workflows found" in str(response.data.get("detail", ""))

        # Verify the workflow was NOT modified
        self.other_workflow.refresh_from_db()
        assert self.other_workflow.enabled is False

    def test_put_can_modify_workflows_from_accessible_projects(self) -> None:
        """
        Test that users CAN PUT (modify) workflows connected to projects they have access to.
        """
        self.login_as(self.limited_user)

        # User SHOULD be able to modify their own workflow
        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.user_workflow.id)},
            raw_data={"enabled": True},
        )

        # Verify the workflow WAS modified
        self.user_workflow.refresh_from_db()
        assert self.user_workflow.enabled is True

    def test_put_cannot_partially_modify_accessible_and_inaccessible_workflows(self) -> None:
        self.login_as(self.limited_user)

        self.get_error_response(
            self.organization.slug,
            qs_params=[
                ("id", str(self.user_workflow.id)),
                ("id", str(self.other_workflow.id)),
            ],
            raw_data={"enabled": True},
            status_code=403,
        )

        self.user_workflow.refresh_from_db()
        self.other_workflow.refresh_from_db()
        assert self.user_workflow.enabled is False
        assert self.other_workflow.enabled is False

    def test_put_cannot_modify_mixed_all_projects_workflow_without_org_write(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=self.user_workflow, detector=all_projects_detector)
        self.login_as(self.limited_user)

        self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(self.user_workflow.id)},
            raw_data={"enabled": True},
            status_code=403,
        )

        self.user_workflow.refresh_from_db()
        assert self.user_workflow.enabled is False


@cell_silo_test
class OrganizationWorkflowDeleteProjectAccessTest(
    OrganizationWorkflowAPITestCase, ProjectAccessTestMixin
):
    """
    Security tests for DELETE endpoint project access filtering.
    """

    method = "DELETE"

    def setUp(self) -> None:
        super().setUp()
        self.setup_project_access_test_data()

    def test_delete_cannot_delete_workflows_from_inaccessible_projects(self) -> None:
        """
        Test that users cannot DELETE workflows connected to projects they don't have
        access to, even when specifying the workflow ID directly.
        This is a regression test for an IDOR vulnerability.
        """
        self.login_as(self.limited_user)

        # User should NOT be able to delete the other workflow
        # Returns 200 (not 204) with "No workflows found" when filtered out
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.other_workflow.id)},
            status_code=200,
        )
        # Should return "No workflows found" because the workflow was filtered out
        assert "No workflows found" in str(response.data.get("detail", ""))

        # Verify the workflow was NOT deleted
        self.other_workflow.refresh_from_db()
        assert self.other_workflow.status != ObjectStatus.PENDING_DELETION
        assert not CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.other_workflow.id,
        ).exists()

    def test_delete_can_edit_workflows_from_accessible_projects(self) -> None:
        """
        Test that users CAN DELETE workflows connected to projects they have access to.
        """
        self.login_as(self.limited_user)

        # User SHOULD be able to delete their own workflow
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={"id": str(self.user_workflow.id)},
                status_code=204,
            )

        # Verify the workflow WAS scheduled for deletion
        self.user_workflow.refresh_from_db()
        assert self.user_workflow.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id=self.user_workflow.id,
        ).exists()

    def test_delete_cannot_partially_delete_accessible_and_inaccessible_workflows(self) -> None:
        self.login_as(self.limited_user)

        self.get_error_response(
            self.organization.slug,
            qs_params=[
                ("id", str(self.user_workflow.id)),
                ("id", str(self.other_workflow.id)),
            ],
            status_code=403,
        )

        self.user_workflow.refresh_from_db()
        self.other_workflow.refresh_from_db()
        assert self.user_workflow.status != ObjectStatus.PENDING_DELETION
        assert self.other_workflow.status != ObjectStatus.PENDING_DELETION
        assert not CellScheduledDeletion.objects.filter(
            model_name="Workflow",
            object_id__in=[self.user_workflow.id, self.other_workflow.id],
        ).exists()

    def test_delete_cannot_delete_mixed_all_projects_workflow_without_org_write(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(workflow=self.user_workflow, detector=all_projects_detector)
        self.login_as(self.limited_user)

        self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(self.user_workflow.id)},
            status_code=403,
        )

        self.user_workflow.refresh_from_db()
        assert self.user_workflow.status != ObjectStatus.PENDING_DELETION
