from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

from sentry.eventstream.base import GroupState
from sentry.models.activity import Activity
from sentry.seer.models.workflow import SeerWorkflowRun, SeerWorkflowStrategy
from sentry.seer.workflows.actions import SeerInvestigationActionHandler
from sentry.seer.workflows.base import SelectedProjects
from sentry.seer.workflows.issue_events import IssueEventSettings, IssueTrigger
from sentry.seer.workflows.scheduled import start_automation_prompt
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.services.eventstore.models import GroupEvent
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.features import with_feature
from sentry.types.activity import ActivityType
from sentry.workflow_engine.models import Action, DataCondition, DetectorWorkflow
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.types import ActionInvocation, WorkflowEventData
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType

PROMPT = "Triage this issue."


@with_feature(["organizations:seer-automations", "organizations:seer-issue-event-automations"])
class IssueEventAutomationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.detector = self.create_detector(project=self.project, type=IssueStreamGroupType.slug)
        self.config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.ISSUE_EVENT_INVESTIGATION,
            enabled=True,
            service_account_id=1,
            extras={
                "trigger_settings": IssueEventSettings(
                    triggers=[IssueTrigger.ISSUE_CREATED, IssueTrigger.ISSUE_RESOLVED]
                ).dict()
            },
        )
        self.workflow = SeerWorkflow(config_id=self.config.id, organization_id=self.organization.id)
        with self.workflow.update_config() as update:
            update.set_action_settings({"prompt": PROMPT})
            update.set_scope(SelectedProjects((self.project.id,)))
        self.config.refresh_from_db()

    def execute(self, event: GroupEvent | Activity, group_state: GroupState | None = None) -> None:
        assert self.config.backing_workflow_id is not None
        with self.captureOnCommitCallbacks(execute=True):
            SeerInvestigationActionHandler.execute(
                ActionInvocation(
                    event_data=WorkflowEventData(
                        event=event, group=self.group, group_state=group_state
                    ),
                    action=Action.objects.get(type=Action.Type.SEER_INVESTIGATION),
                    detector=self.detector,
                    notification_uuid=str(uuid4()),
                    workflow_id=self.config.backing_workflow_id,
                )
            )

    def group_event(self) -> GroupEvent:
        return self.store_event(data={}, project_id=self.project.id).for_group(self.group)

    def trigger_keys(self) -> list[str | None]:
        return list(SeerWorkflowRun.objects.order_by("id").values_list("trigger_key", flat=True))

    def test_settings_build_the_backing_workflow(self) -> None:
        workflow = self.config.backing_workflow
        assert workflow is not None

        def conditions() -> set[str]:
            return set(
                DataCondition.objects.filter(
                    condition_group=workflow.when_condition_group
                ).values_list("type", flat=True)
            )

        assert conditions() == {Condition.FIRST_SEEN_EVENT, Condition.ISSUE_RESOLVED_TRIGGER}
        assert list(
            DetectorWorkflow.objects.filter(workflow=workflow).values_list("detector_id", flat=True)
        ) == [self.detector.id]

        with self.workflow.update_config() as update:
            update.set_trigger_settings(
                {"triggers": [IssueTrigger.ISSUE_UNRESOLVED, IssueTrigger.SEER_CODING_COMPLETED]}
            )
            update.set_scope(SelectedProjects(()))

        assert conditions() == {
            Condition.REGRESSION_EVENT,
            Condition.REAPPEARED_EVENT,
            Condition.SEER_ACTIVITY_TRIGGER,
        }
        assert not DetectorWorkflow.objects.filter(workflow=workflow).exists()

    def test_selected_triggers_start_one_prompt_run_each(self) -> None:
        new = GroupState(
            id=self.group.id, is_new=True, is_regression=False, is_new_group_environment=True
        )
        regression = GroupState(
            id=self.group.id, is_new=False, is_regression=True, is_new_group_environment=False
        )
        resolved = self.create_group_activity(
            group=self.group, type=ActivityType.SET_RESOLVED.value
        )
        with patch.object(start_automation_prompt, "delay") as start:
            self.execute(self.group_event(), new)
            self.execute(self.group_event(), new)
            self.execute(self.group_event(), regression)
            self.execute(resolved)

        assert self.trigger_keys() == [
            f"issue.created:{self.group.id}",
            f"issue.resolved:{self.group.id}:{resolved.id}",
        ]
        assert start.call_count == 2
        kwargs = start.call_args_list[0].kwargs
        assert kwargs["project_ids"] == [self.project.id]
        assert kwargs["prompt"].startswith(PROMPT)
        assert "event: issue.created" in kwargs["prompt"]
        assert self.group.qualified_short_id in kwargs["prompt"]
