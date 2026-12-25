from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

import meteorjson as orjson

from sentry.eventstream.base import GroupState
from sentry.models.activity import Activity
from sentry.seer.models.workflow import SeerWorkflowRun, SeerWorkflowStrategy
from sentry.seer.workflows.actions import SeerInvestigationActionHandler
from sentry.seer.workflows.base import IssueTrigger, SelectedMonitors
from sentry.seer.workflows.prompt_sections import PROMPT_SECTIONS_FEATURE
from sentry.seer.workflows.scheduled import start_automation_prompt
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.services.eventstore.models import GroupEvent
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.features import with_feature
from sentry.types.activity import ActivityType
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.types import ActionInvocation, WorkflowEventData
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType

PROMPT = "Triage this issue."


@with_feature("organizations:seer-automations")
class TriggeredAutomationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.detector = self.create_detector(project=self.project, type=IssueStreamGroupType.slug)
        self.config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.TRIGGERED_INVESTIGATION,
            enabled=True,
            service_account_id=1,
        )
        self.workflow = SeerWorkflow(config_id=self.config.id, organization_id=self.organization.id)
        with self.workflow.update_config() as update:
            update.set_action_settings({"prompt": PROMPT})
            update.set_scope(SelectedMonitors((self.detector.id,)))
            update.set_triggers(
                [
                    IssueTrigger.ISSUE_CREATED,
                    IssueTrigger.ISSUE_RESOLVED,
                    IssueTrigger.ISSUE_ESCALATED,
                ]
            )
        self.config.refresh_from_db()

    def execute(
        self,
        event: GroupEvent | Activity,
        group_state: GroupState | None = None,
        has_escalated: bool = False,
    ) -> None:
        assert self.config.backing_workflow_id is not None
        with self.captureOnCommitCallbacks(execute=True):
            SeerInvestigationActionHandler.execute(
                ActionInvocation(
                    event_data=WorkflowEventData(
                        event=event,
                        group=self.group,
                        group_state=group_state,
                        has_escalated=has_escalated,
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
            escalated = self.group_event()
            self.execute(escalated, has_escalated=True)

        assert self.trigger_keys() == [
            f"issue.created:{self.group.id}",
            f"issue.resolved:{self.group.id}:{resolved.id}",
            f"issue.escalated:{self.group.id}:{escalated.event_id}",
        ]
        assert start.call_count == 3
        kwargs = start.call_args_list[0].kwargs
        assert kwargs["project_ids"] == [self.project.id]
        assert kwargs["prompt"].startswith(PROMPT)
        assert "type: issue.created" in kwargs["prompt"]
        assert self.group.qualified_short_id in kwargs["prompt"]

    @with_feature(PROMPT_SECTIONS_FEATURE)
    def test_schema_comes_from_the_saved_prompt_and_excludes_the_trigger(self) -> None:
        new = GroupState(
            id=self.group.id, is_new=True, is_regression=False, is_new_group_environment=True
        )
        schema = {
            "reportSections": ["Triage"],
            "outputSchema": {
                "type": "object",
                "properties": {
                    "triage": {"type": "string", "description": "Assess the issue."},
                    "priority": {"type": "string", "enum": ["low", "medium", "high"]},
                },
                "required": ["triage"],
            },
        }
        with (
            patch(
                "sentry.seer.workflows.prompt_sections.run_oneshot",
                return_value=schema,
            ) as oneshot,
            patch.object(start_automation_prompt, "delay") as start,
            self.tasks(),
        ):
            self.execute(self.group_event(), new)

        assert oneshot.call_args.args[1] == {"prompt": PROMPT}
        prompt = start.call_args.kwargs["prompt"]
        assert self.group.qualified_short_id in prompt
        assert prompt.startswith(f"{PROMPT}\n\n<trigger>")
        assert prompt.index("</trigger>") < prompt.index("<output_sections>")
        layout = orjson.loads(prompt.split("<output_sections>")[1].split("</output_sections>")[0])
        assert layout == schema
        assert "report_schema" not in start.call_args.kwargs
        assert start.call_args.kwargs["project_ids"] == [self.project.id]
