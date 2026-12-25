import pytest
from jsonschema import ValidationError

from sentry.models.group import Group
from sentry.models.groupassignee import GroupAssignee
from sentry.workflow_engine.handlers.condition.assigned_to_handler import AssignedToConditionHandler
from sentry.workflow_engine.models import DataConditionGroup
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.preview import ActionFilterPreviewPlan
from sentry.workflow_engine.types import WorkflowEventData
from tests.sentry.workflow_engine.handlers.condition.test_base import ConditionTestCase


class TestAssignedToCondition(ConditionTestCase):
    condition = Condition.ASSIGNED_TO

    def setUp(self) -> None:
        super().setUp()
        self.event_data = WorkflowEventData(event=self.group_event, group=self.group_event.group)
        self.dc = self.create_data_condition(
            type=self.condition,
            comparison={
                "target_type": "Member",
                "target_identifier": 0,
            },
            condition_result=True,
        )

    def test_json_schema(self) -> None:
        self.dc.comparison.update({"target_type": "Team"})
        self.dc.save()

        self.dc.comparison.update({"target_type": "asdf"})
        with pytest.raises(ValidationError):
            self.dc.save()

        self.dc.comparison.update({"target_identifier": False})
        with pytest.raises(ValidationError):
            self.dc.save()

        self.dc.comparison.update({"hello": "there"})
        with pytest.raises(ValidationError):
            self.dc.save()

        self.dc.comparison.update({"target_type": "Unassigned", "target_identifier": 0})
        with pytest.raises(ValidationError):
            self.dc.save()

    def test_assigned_to_member_passes(self) -> None:
        GroupAssignee.objects.create(user_id=self.user.id, group=self.group, project=self.project)
        self.dc.update(comparison={"target_type": "Member", "target_identifier": self.user.id})
        self.assert_passes(self.dc, self.event_data)

    def test_preview_filters_groups_by_assignee(self) -> None:
        other_group = self.create_group(project=self.project)
        GroupAssignee.objects.create(
            user_id=self.user.id,
            group=self.group,
            project=self.project,
        )
        plan = ActionFilterPreviewPlan(DataConditionGroup.Type.ALL)

        AssignedToConditionHandler.preview_behavior.filter_preview(
            plan, {"target_type": "Member", "target_identifier": self.user.id}
        )

        matching_group_ids = set(
            Group.objects.filter(id__in=[self.group.id, other_group.id])
            .filter(*plan.group_filters)
            .values_list("id", flat=True)
        )
        assert matching_group_ids == {self.group.id}

    def test_assigned_to_member_fails(self) -> None:
        user = self.create_user()
        GroupAssignee.objects.create(user_id=user.id, group=self.group, project=self.project)
        self.dc.update(comparison={"target_type": "Member", "target_identifier": self.user.id})
        self.assert_does_not_pass(self.dc, self.event_data)

    def test_assigned_to_team_passes(self) -> None:
        GroupAssignee.objects.create(team=self.team, group=self.group, project=self.project)
        self.dc.update(comparison={"target_type": "Team", "target_identifier": self.team.id})
        self.assert_passes(self.dc, self.event_data)

    def test_assigned_to_team_passes_with_string_identifier(self) -> None:
        # Already-stored string IDs (e.g. from Terraform / OpenAPI string unions)
        # must still match integer assignee FKs at evaluate time.
        GroupAssignee.objects.create(team=self.team, group=self.group, project=self.project)
        self.dc.update(comparison={"target_type": "Team", "target_identifier": str(self.team.id)})
        self.assert_passes(self.dc, self.event_data)

    def test_assigned_to_member_passes_with_string_identifier(self) -> None:
        GroupAssignee.objects.create(user_id=self.user.id, group=self.group, project=self.project)
        self.dc.update(comparison={"target_type": "Member", "target_identifier": str(self.user.id)})
        self.assert_passes(self.dc, self.event_data)

    def test_assigned_to_team_fails(self) -> None:
        team = self.create_team(self.organization)
        GroupAssignee.objects.create(team=team, group=self.group, project=self.project)
        self.dc.update(comparison={"target_type": "Team", "target_identifier": self.team.id})
        self.assert_does_not_pass(self.dc, self.event_data)

    def test_assigned_to_no_one_passes(self) -> None:
        self.dc.update(comparison={"target_type": "Unassigned"})
        self.assert_passes(self.dc, self.event_data)

    def test_assigned_to_no_one_fails(self) -> None:
        GroupAssignee.objects.create(user_id=self.user.id, group=self.group, project=self.project)
        self.dc.update(comparison={"target_type": "Unassigned"})
        self.assert_does_not_pass(self.dc, self.event_data)

    def test_evaluate_value_reflects_assignment_changes_after_caching(self) -> None:
        # First evaluation caches the empty assignee list for 60 seconds.
        self.dc.update(comparison={"target_type": "Unassigned"})
        self.assert_passes(self.dc, self.event_data)

        # Assigning must invalidate that cache: a fresh event (e.g. a
        # regression seconds later) sees the team assignee.
        GroupAssignee.objects.assign(self.group, self.team, acting_user=self.user)
        self.dc.update(comparison={"target_type": "Team", "target_identifier": self.team.id})
        self.assert_passes(
            self.dc,
            WorkflowEventData(event=self.group_event, group=self.group_event.group),
        )

        # Deassigning must invalidate it too, so Unassigned matches again.
        GroupAssignee.objects.deassign(self.group, acting_user=self.user)
        self.dc.update(comparison={"target_type": "Unassigned"})
        self.assert_passes(
            self.dc,
            WorkflowEventData(event=self.group_event, group=self.group_event.group),
        )

    def test_render_label_team_in_org(self) -> None:
        label = AssignedToConditionHandler.render_label(
            {"targetType": "Team", "targetIdentifier": self.team.id},
            organization_id=self.organization.id,
        )
        assert label == f"The issue is assigned to team #{self.team.slug}"

    def test_render_label_team_foreign_org(self) -> None:
        other_org = self.create_organization()
        other_team = self.create_team(organization=other_org)
        label = AssignedToConditionHandler.render_label(
            {"targetType": "Team", "targetIdentifier": other_team.id},
            organization_id=self.organization.id,
        )
        assert other_team.slug not in label
        assert label == "The issue is assigned to Team"

    def test_render_label_member_in_org(self) -> None:
        label = AssignedToConditionHandler.render_label(
            {"targetType": "Member", "targetIdentifier": self.user.id},
            organization_id=self.organization.id,
        )
        assert label == f"The issue is assigned to {self.user.username}"

    def test_render_label_member_foreign_org(self) -> None:
        other_org = self.create_organization()
        other_user = self.create_user(email="foreign@example.com")
        self.create_member(user=other_user, organization=other_org)
        label = AssignedToConditionHandler.render_label(
            {"targetType": "Member", "targetIdentifier": other_user.id},
            organization_id=self.organization.id,
        )
        assert other_user.username not in label
        assert other_user.email not in label
        assert label == "The issue is assigned to Member"
