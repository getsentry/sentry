from dataclasses import replace
from datetime import timedelta
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

import pytest
from django.utils import timezone
from rediscluster.exceptions import RedisClusterException
from sentry_protos.taskbroker.v1.taskbroker_pb2 import RetryState, TaskActivation
from taskbroker_client.state import clear_current_task, set_current_task

from sentry import features
from sentry.eventstream.base import GroupState
from sentry.grouping.grouptype import ErrorGroupType
from sentry.incidents.grouptype import MetricIssue
from sentry.models.activity import Activity
from sentry.models.environment import Environment
from sentry.models.groupenvironment import GroupEnvironment
from sentry.services.eventstore.models import GroupEvent
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.types.activity import ActivityType
from sentry.types.group import PriorityLevel
from sentry.utils import json
from sentry.utils.cache import cache
from sentry.workflow_engine.buffer.batch_client import (
    DelayedWorkflowClient,
    DelayedWorkflowItem,
    ProjectDelayedWorkflowClient,
)
from sentry.workflow_engine.defaults.detectors import (
    ensure_default_all_projects_detector,
    ensure_organization_activity_detector,
)
from sentry.workflow_engine.models import DataConditionGroup, Workflow
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.models.workflow_fire_history import WorkflowFireHistory
from sentry.workflow_engine.processors.contexts.workflow_event_context import WorkflowEventContext
from sentry.workflow_engine.processors.data_condition_group import (
    get_data_conditions_for_group,
)
from sentry.workflow_engine.processors.evaluations import (
    DataConditionGroupEvaluation,
    ProcessWorkflowsResult,
    WorkflowEvaluationOutcome,
)
from sentry.workflow_engine.processors.evaluations.eap import EAPEmitter
from sentry.workflow_engine.processors.evaluations.logging import LoggingEmitter
from sentry.workflow_engine.processors.workflow import (
    EvaluationStats,
    _evaluate_workflows,
    enqueue_workflows,
    evaluate_workflow_triggers,
    evaluate_workflows_action_filters,
    get_activity_workflows,
    get_environment_by_event,
    is_activity_workflow_enabled,
    process_workflows,
    select_workflows,
)
from sentry.workflow_engine.registry import condition_handler_registry
from sentry.workflow_engine.tasks.workflows import process_workflows_event
from sentry.workflow_engine.types import (
    ConditionError,
    WorkflowEventData,
    WorkflowTriggerDataConditionHandler,
    WorkflowType,
)
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType
from tests.sentry.workflow_engine.test_base import BaseWorkflowTest, OrganizationEvent

FROZEN_TIME = before_now(days=1).replace(hour=1, minute=30, second=0, microsecond=0)
ERR = ConditionError(msg="test")


def _triggered_when_eval(error: ConditionError | None = None) -> DataConditionGroupEvaluation:
    """A triggered WHEN-group evaluation, as passed to evaluate_workflows_action_filters."""
    return DataConditionGroupEvaluation(
        result=True,
        triggered=True,
        error=error,
        data={"condition_evaluations": [], "logic_type": DataConditionGroup.Type.ANY},
    )


def _triggered_workflow_ids(result: ProcessWorkflowsResult) -> set[int]:
    return {
        workflow_id
        for workflow_id, evaluation in result.evaluations.items()
        if evaluation.triggered
    }


class TestProcessWorkflows(BaseWorkflowTest):
    def setUp(self) -> None:
        (
            self.workflow,
            self.detector,
            self.detector_workflow,
            self.workflow_triggers,
        ) = self.create_detector_and_workflow()

        self.error_workflow, self.error_detector, self.detector_workflow_error, _ = (
            self.create_detector_and_workflow(
                name_prefix="error",
                workflow_triggers=self.create_data_condition_group(),
                detector_type=ErrorGroupType.slug,
            )
        )

        self.group, self.event, self.group_event = self.create_group_event(
            group_type_id=MetricIssue.type_id
        )
        self.event_data = WorkflowEventData(
            event=self.group_event,
            group=self.group,
            group_state=GroupState(
                id=1, is_new=False, is_regression=True, is_new_group_environment=False
            ),
        )
        self.issue_stream_detector = self.create_detector(
            project=self.project,
            type=IssueStreamGroupType.slug,
        )
        self.batch_client = DelayedWorkflowClient()

    def test_skips_disabled_workflows(self) -> None:
        workflow_triggers = self.create_data_condition_group()
        self.create_data_condition(
            condition_group=workflow_triggers,
            type=Condition.EVENT_SEEN_COUNT,
            comparison=1,
            condition_result=True,
        )
        workflow = self.create_workflow(
            name="disabled_workflow", when_condition_group=workflow_triggers, enabled=False
        )
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=workflow,
        )

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert _triggered_workflow_ids(result) == {self.error_workflow.id}

    def test_filters_cross_org_workflows(self) -> None:
        other_org = self.create_organization()
        cross_org_triggers = self.create_data_condition_group()
        self.create_data_condition(
            condition_group=cross_org_triggers,
            type=Condition.EVENT_SEEN_COUNT,
            comparison=1,
            condition_result=True,
        )
        cross_org_workflow = self.create_workflow(
            name="cross_org_workflow",
            organization=other_org,
            when_condition_group=cross_org_triggers,
        )
        # Stale DetectorWorkflow left behind after project transfer
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=cross_org_workflow,
        )
        self.create_workflow_action(cross_org_workflow)
        _, action = self.create_workflow_action(self.error_workflow)

        with patch("sentry.workflow_engine.processors.action.fire_actions") as fire_actions:
            result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert _triggered_workflow_ids(result) == {self.error_workflow.id}
        assert cross_org_workflow.id not in result.evaluations
        history = WorkflowFireHistory.objects.get()
        assert history.workflow_id == self.error_workflow.id
        fire_actions.assert_called_once()
        assert list(fire_actions.call_args.args[0]) == [action]
        assert fire_actions.call_args.kwargs["workflow_uuid_map"] == {
            self.error_workflow.id: str(history.notification_uuid)
        }

    def test_error_event(self) -> None:
        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert _triggered_workflow_ids(result) == {self.error_workflow.id}

    @patch("sentry.workflow_engine.processors.workflow.log_context.set_verbose")
    def test_enables_debug_logging_for_selected_workflow(self, mock_set_verbose: MagicMock) -> None:
        with self.options(
            {"workflow_engine.process_workflows_debug_workflow_ids": [self.error_workflow.id]}
        ):
            process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        mock_set_verbose.assert_called_once_with(True)

    @patch("sentry.workflow_engine.processors.workflow.log_context.set_verbose")
    def test_does_not_enable_debug_logging_for_unselected_workflow(
        self, mock_set_verbose: MagicMock
    ) -> None:
        with self.options(
            {"workflow_engine.process_workflows_debug_workflow_ids": [self.workflow.id]}
        ):
            process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        mock_set_verbose.assert_not_called()

    @patch("sentry.workflow_engine.processors.action.fire_actions")
    def test_process_workflows_event(self, mock_fire_actions: MagicMock) -> None:
        # Create an action so fire_actions will be called
        self.create_workflow_action(workflow=self.error_workflow)

        process_workflows_event(
            event_id=self.event.event_id,
            group_id=self.group.id,
            occurrence_id=self.group_event.occurrence_id,
            group_state={
                "id": 1,
                "is_new": False,
                "is_regression": True,
                "is_new_group_environment": False,
            },
            has_escalated=False,
        )
        mock_fire_actions.assert_called_once()
        history = WorkflowFireHistory.objects.get(workflow=self.error_workflow)
        assert mock_fire_actions.call_args.kwargs["workflow_uuid_map"] == {
            self.error_workflow.id: str(history.notification_uuid)
        }

    def _process_workflows_event_on_attempt(self, retry_state: RetryState) -> None:
        assert self.event_data.group_state is not None
        set_current_task(TaskActivation(retry_state=retry_state))
        try:
            process_workflows_event(
                event_id=self.event.event_id,
                group_id=self.group.id,
                occurrence_id=self.group_event.occurrence_id,
                group_state=self.event_data.group_state,
                has_escalated=False,
            )
        finally:
            clear_current_task()

    def test_retries_redis_disconnect_enqueuing_delayed_workflow(self) -> None:
        self.create_workflow_action(self.error_workflow)
        delayed_group, _ = self.create_workflow_action(self.error_workflow)
        self.create_data_condition(
            condition_group=delayed_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1h", "value": 100},
            condition_result=True,
        )

        with (
            patch.object(
                ProjectDelayedWorkflowClient, "push_to_hash", side_effect=RedisClusterException
            ),
            patch("sentry.utils.exceptions.sentry_sdk.capture_exception") as capture_exception,
            patch("sentry.workflow_engine.processors.action.fire_actions") as fire_actions,
            pytest.raises(RedisClusterException),
        ):
            self._process_workflows_event_on_attempt(RetryState(attempts=0, max_attempts=3))

        capture_exception.assert_not_called()
        fire_actions.assert_not_called()

    @patch("sentry.workflow_engine.processors.action.fire_actions")
    def test_retries_redis_disconnect_reading_issue_occurrences(self, fire_actions: Mock) -> None:
        self.group.update(times_seen=1)
        action_group, action = self.create_workflow_action(self.error_workflow)
        self.create_data_condition(
            condition_group=action_group,
            type=Condition.ISSUE_OCCURRENCES,
            comparison={"value": 1},
            condition_result=True,
        )

        with (
            patch(
                "sentry.workflow_engine.handlers.condition.issue_occurrences_handler."
                "fetch_buffered_group_stats",
                side_effect=RedisClusterException,
            ),
            patch("sentry.utils.exceptions.sentry_sdk.capture_exception") as capture_exception,
            pytest.raises(RedisClusterException),
        ):
            self._process_workflows_event_on_attempt(RetryState(attempts=1, max_attempts=4))

        capture_exception.assert_not_called()
        fire_actions.assert_not_called()

        self._process_workflows_event_on_attempt(RetryState(attempts=2, max_attempts=4))
        fire_actions.assert_called_once()
        assert list(fire_actions.call_args.args[0]) == [action]

    @with_feature("projects:servicehooks")
    @patch("sentry.sentry_apps.tasks.service_hooks.process_service_hook")
    def test_process_workflows_event__service_hooks_event_alert(
        self, mock_process_service_hook: MagicMock
    ) -> None:
        hook = self.create_service_hook(
            project=self.project,
            organization=self.project.organization,
            actor=self.user,
            events=["event.alert"],
        )
        project2 = self.create_project(organization=self.organization)
        self.create_service_hook(
            project=project2,
            organization=self.project.organization,
            actor=self.user,
            events=["event.alert"],
        )

        self.create_workflow_action(workflow=self.error_workflow)

        process_workflows_event(
            event_id=self.event.event_id,
            group_id=self.group.id,
            occurrence_id=self.group_event.occurrence_id,
            group_state={
                "id": 1,
                "is_new": False,
                "is_regression": True,
                "is_new_group_environment": False,
            },
            has_escalated=False,
        )

        mock_process_service_hook.delay.assert_called_once_with(
            servicehook_id=hook.id,
            project_id=self.project.id,
            group_id=self.group.id,
            event_id=self.event.event_id,
        )

    @with_feature("projects:servicehooks")
    @patch("sentry.sentry_apps.tasks.service_hooks.process_service_hook")
    def test_process_workflows_event__service_hooks_event_created(
        self, mock_process_service_hook: MagicMock
    ) -> None:
        hook = self.create_service_hook(
            project=self.project,
            organization=self.project.organization,
            actor=self.user,
            events=["event.created"],
        )
        self.create_service_hook(
            project=self.project,
            organization=self.project.organization,
            actor=self.user,
            events=["event.alert"],
        )

        process_workflows_event(
            event_id=self.event.event_id,
            group_id=self.group.id,
            occurrence_id=self.group_event.occurrence_id,
            group_state={
                "id": 1,
                "is_new": False,
                "is_regression": True,
                "is_new_group_environment": False,
            },
            has_escalated=False,
        )

        # no actions to fire, only event.created service hook fired
        mock_process_service_hook.delay.assert_called_once_with(
            servicehook_id=hook.id,
            project_id=self.project.id,
            group_id=self.group.id,
            event_id=self.event.event_id,
        )

    @patch("sentry.workflow_engine.processors.action.fire_actions")
    @patch("sentry.workflow_engine.processors.action.get_eligible_actions")
    def test_populate_workflow_env_for_filters(
        self, mock_filter: MagicMock, mock_fire_actions: MagicMock
    ) -> None:
        action = self.create_action()
        mock_filter.return_value = (
            [action],
            {action.id: self.error_workflow.id},
            {self.error_workflow.id},
        )

        # this should not pass because the environment is not None
        self.error_workflow.update(environment=self.group_event.get_environment())
        error_workflow_filters = self.create_data_condition_group(
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT
        )
        self.create_data_condition(
            condition_group=error_workflow_filters,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
            condition_result=True,
        )
        self.create_workflow_data_condition_group(
            workflow=self.error_workflow, condition_group=error_workflow_filters
        )

        workflow_triggers = self.create_data_condition_group(
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT
        )
        workflow_filters = self.create_data_condition_group(
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT
        )
        # this should pass because the environment is None
        self.create_data_condition(
            condition_group=workflow_filters,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
            condition_result=True,
        )
        workflow = self.create_workflow(
            name="testy",
            when_condition_group=workflow_triggers,
        )
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=workflow,
        )
        self.create_workflow_data_condition_group(
            workflow=workflow, condition_group=workflow_filters
        )

        assert self.event_data.group_state
        self.event_data.group_state["is_new"] = True

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        mock_filter.assert_called_with({workflow_filters}, self.event_data, activity_detector=None)
        assert result.evaluations[workflow.id].triggered

    def test_same_environment_only(self) -> None:
        env = self.create_environment(project=self.project)
        other_env = self.create_environment(project=self.project)

        self.group, self.event, self.group_event = self.create_group_event(environment=env.name)
        self.event_data = WorkflowEventData(
            event=self.group_event,
            group=self.group,
            group_state=GroupState(
                id=1, is_new=False, is_regression=True, is_new_group_environment=False
            ),
        )

        # only processes workflows with the same env or no env specified
        self.error_workflow.update(environment=None)

        dcg = self.create_data_condition_group()
        non_matching_env_workflow = self.create_workflow(
            when_condition_group=dcg, environment=self.create_environment()
        )
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=non_matching_env_workflow,
        )

        matching_dcg = self.create_data_condition_group()
        matching_env_workflow = self.create_workflow(
            when_condition_group=matching_dcg,
            environment=env,
        )
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=matching_env_workflow,
        )

        mismatched_dcg = self.create_data_condition_group()
        mismatched_env_workflow = self.create_workflow(
            when_condition_group=mismatched_dcg, environment=other_env
        )
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=mismatched_env_workflow,
        )

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert _triggered_workflow_ids(result) == {
            self.error_workflow.id,
            matching_env_workflow.id,
        }

    def _activity_event_data(self) -> WorkflowEventData:
        activity = Activity(
            project=self.project,
            group=self.group,
            type=ActivityType.SET_RESOLVED.value,
        )
        activity.save()
        return WorkflowEventData(event=activity, group=self.group)

    def test_activity_environment_from_group(self) -> None:
        # An Activity carries no environment of its own, so it comes from the group.
        env = self.create_environment(project=self.project)
        GroupEnvironment.objects.create(group_id=self.group.id, environment_id=env.id)

        assert get_environment_by_event(self._activity_event_data()) == env

    def test_activity_with_incomplete_trigger_skips_action_processing(self) -> None:
        self.group.update(priority=PriorityLevel.HIGH)
        trigger_group = self.create_data_condition_group(logic_type=DataConditionGroup.Type.ALL)
        self.create_data_condition(
            condition_group=trigger_group,
            type=Condition.ISSUE_PRIORITY_EQUALS,
            comparison=PriorityLevel.HIGH,
            condition_result=True,
        )
        self.create_data_condition(
            condition_group=trigger_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1h", "value": 100},
            condition_result=True,
        )
        self.workflow.update(when_condition_group=trigger_group)
        self.create_workflow_action(self.workflow)
        event_data = self._activity_event_data()

        with (
            patch("sentry.workflow_engine.processors.workflow.enqueue_workflows") as enqueue,
            patch(
                "sentry.workflow_engine.processors.action.get_eligible_actions",
                return_value=([], {}, set()),
            ) as suppress_actions,
        ):
            result = process_workflows(
                self.batch_client, event_data, FROZEN_TIME, detector=self.detector
            )

        # The fast condition passed, but activities cannot complete slow conditions.
        evaluation = result.evaluations[self.workflow.id]
        assert evaluation.triggered
        assert evaluation.data["filter_group_evals"] == []
        assert evaluation.result == []
        enqueue.assert_not_called()
        suppress_actions.assert_not_called()

    # The unresolved cases all return None, so each also asserts its metric outcome to prove
    # which branch it took.

    @patch("sentry.workflow_engine.processors.workflow.metrics_incr")
    def test_activity_environment_when_group_has_no_environment(
        self, mock_metrics_incr: MagicMock
    ) -> None:
        assert get_environment_by_event(self._activity_event_data()) is None
        mock_metrics_incr.assert_called_once_with(
            "process_workflows.activity_environment", tags={"outcome": "missing"}
        )

    @patch("sentry.workflow_engine.processors.workflow.metrics_incr")
    def test_activity_environment_when_group_has_multiple_environments(
        self, mock_metrics_incr: MagicMock
    ) -> None:
        # No single environment resolved the group, so it stays unscoped.
        for _ in range(2):
            GroupEnvironment.objects.create(
                group_id=self.group.id,
                environment_id=self.create_environment(project=self.project).id,
            )

        assert get_environment_by_event(self._activity_event_data()) is None
        mock_metrics_incr.assert_called_once_with(
            "process_workflows.activity_environment", tags={"outcome": "ambiguous"}
        )

    @patch("sentry.workflow_engine.processors.workflow.metrics_incr")
    def test_activity_environment_when_environment_was_deleted(
        self, mock_metrics_incr: MagicMock
    ) -> None:
        # Deleting an Environment through the ORM cascades to its GroupEnvironment rows, so
        # delete it first and then create the orphaned row the database itself would allow.
        env = self.create_environment(project=self.project)
        deleted_env_id = env.id
        env.delete()
        GroupEnvironment.objects.create(group_id=self.group.id, environment_id=deleted_env_id)
        cache.clear()

        assert get_environment_by_event(self._activity_event_data()) is None
        mock_metrics_incr.assert_called_once_with(
            "process_workflows.activity_environment", tags={"outcome": "deleted"}
        )

    def test_issue_occurrence_event(self) -> None:
        issue_occurrence = self.build_occurrence(evidence_data={"detector_id": self.detector.id})
        self.group_event.occurrence = issue_occurrence
        self.group_event.group.type = issue_occurrence.type.type_id

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert _triggered_workflow_ids(result) == {self.workflow.id}

    def test_regressed_event(self) -> None:
        dcg = self.create_data_condition_group()
        self.create_data_condition(
            type=Condition.REGRESSION_EVENT,
            comparison=True,
            condition_result=True,
            condition_group=dcg,
        )

        workflow = self.create_workflow(when_condition_group=dcg)
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=workflow,
        )

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert _triggered_workflow_ids(result) == {
            self.error_workflow.id,
            workflow.id,
        }

    @patch("sentry.utils.metrics.incr")
    @patch("sentry.workflow_engine.processors.detector.logger")
    def test_no_detector(self, mock_logger: MagicMock, mock_incr: MagicMock) -> None:
        self.group_event.occurrence = self.build_occurrence(evidence_data={})
        self.issue_stream_detector.delete()

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert result.evaluations == {}
        assert result.outcome == WorkflowEvaluationOutcome.NO_DETECTOR

    @patch("sentry.utils.metrics.incr")
    @patch("sentry.workflow_engine.processors.detector.logger")
    def test_no_issue_stream_detector(self, mock_logger: MagicMock, mock_incr: MagicMock) -> None:
        self.issue_stream_detector.delete()
        self.group.update(type=ErrorGroupType.type_id)

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        mock_incr.assert_any_call(
            "workflow_engine.detectors.error", tags={"detector_type": "issue_stream"}
        )
        mock_logger.exception.assert_called_once_with(
            "Issue stream detector not found for event",
            extra={
                "project_id": self.group.project_id,
                "group_id": self.group_event.group_id,
            },
        )

    @patch("sentry.workflow_engine.processors.workflow.logger")
    def test_no_environment(self, mock_logger: MagicMock) -> None:
        Environment.objects.all().delete()
        cache.clear()
        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        assert result.evaluations == {}
        assert result.outcome == WorkflowEvaluationOutcome.ENVIRONMENT_NOT_FOUND

        mock_logger.info.assert_called_once_with(
            "workflow_engine.process_workflows.environment_not_found",
            extra={"event_id": self.event.event_id},
        )

    @patch("sentry.utils.metrics.incr")
    @patch("sentry.workflow_engine.processors.detector.logger")
    def test_no_metrics_triggered(self, mock_logger: MagicMock, mock_incr: MagicMock) -> None:
        self.group.update(type=ErrorGroupType.type_id)

        self.error_detector.delete()
        self.issue_stream_detector.delete()

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        mock_incr.assert_any_call(
            "workflow_engine.detectors.error", tags={"detector_type": "issue_stream"}
        )
        mock_logger.exception.assert_called()

    @patch("sentry.utils.metrics.incr")
    def test_metrics_with_workflows(self, mock_incr: MagicMock) -> None:
        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        mock_incr.assert_any_call(
            "workflow_engine.process_workflows",
            1,
            tags={"detector_type": self.error_detector.type},
        )

    @patch("sentry.utils.metrics.incr")
    def test_metrics_triggered_workflows(self, mock_incr: MagicMock) -> None:
        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        mock_incr.assert_any_call(
            "workflow_engine.process_workflows.triggered_workflows",
            1,
            tags={"detector_type": self.error_detector.type},
        )

    @patch("sentry.workflow_engine.processors.action.trigger_action.apply_async")
    def test_workflow_fire_history_with_action_deduping(
        self, mock_trigger_action: MagicMock
    ) -> None:
        self.action_group, self.action = self.create_workflow_action(workflow=self.error_workflow)

        error_workflow_2 = self.create_workflow(
            name="error_workflow_2",
            when_condition_group=self.create_data_condition_group(),
        )
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=error_workflow_2,
        )
        self.action_group_2, self.action_2 = self.create_workflow_action(workflow=error_workflow_2)

        error_workflow_3 = self.create_workflow(
            name="error_workflow_3",
            when_condition_group=self.create_data_condition_group(),
        )
        self.create_detector_workflow(
            detector=self.error_detector,
            workflow=error_workflow_3,
        )
        self.action_group_3, self.action_3 = self.create_workflow_action(workflow=error_workflow_3)

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        assert WorkflowFireHistory.objects.count() == 3
        assert mock_trigger_action.call_count == 1

    def test_uses_issue_stream_workflows(self) -> None:
        issue_occurrence = self.build_occurrence()
        self.group_event.occurrence = issue_occurrence
        self.group.update(type=issue_occurrence.type.type_id)

        self.error_workflow.delete()

        issue_stream_workflow, _, _, _ = self.create_detector_and_workflow(
            name_prefix="issue_stream",
            workflow_triggers=self.create_data_condition_group(),
            detector_type=IssueStreamGroupType.slug,
        )

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        assert _triggered_workflow_ids(result) == {issue_stream_workflow.id}
        assert not result.has_triggered_actions()

    def test_multiple_detectors__preferred(self) -> None:
        self.create_detector_workflow(
            detector=self.issue_stream_detector,
            workflow=self.error_workflow,
        )

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert _triggered_workflow_ids(result) == {self.error_workflow.id}

    @override_options({"workflow_engine.all_projects_detectors.rollout-rate": 1.0})
    def test_all_projects_workflow_via_process_workflows(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)

        all_projects_triggers = self.create_data_condition_group()
        self.create_data_condition(
            condition_group=all_projects_triggers,
            type=Condition.EVENT_SEEN_COUNT,
            comparison=1,
            condition_result=True,
        )
        all_projects_workflow = self.create_workflow(
            name="all_projects_workflow",
            when_condition_group=all_projects_triggers,
            organization=self.organization,
        )
        self.create_detector_workflow(
            detector=all_projects_detector,
            workflow=all_projects_workflow,
        )

        result = process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        assert all_projects_workflow.id in result.evaluations
        assert all_projects_workflow.id in _triggered_workflow_ids(result)


class TestActivityWorkflowSelection(BaseWorkflowTest):
    def setUp(self) -> None:
        self.detector = self.create_detector(type=ErrorGroupType.slug)
        self.alert = self.create_workflow()
        self.create_detector_workflow(detector=self.detector, workflow=self.alert)
        self.inbox = self.create_workflow(type=WorkflowType.INBOX)
        self.activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.ASSIGNED.value,
            data={"assignee": str(self.user.id), "assigneeType": "user"},
        )
        self.event_data = WorkflowEventData(event=self.activity, group=self.group)

    def test_flag_defaults_off_and_is_backend_only(self) -> None:
        assert not is_activity_workflow_enabled(self.organization)
        assert (
            "organizations:workflow-engine-activity-workflows"
            not in features.default_manager.exposed_features
        )
        with patch(
            "sentry.workflow_engine.processors.workflow.get_activity_workflows_by_organization"
        ) as lookup:
            result = process_workflows(
                DelayedWorkflowClient(), self.event_data, FROZEN_TIME, detector=self.detector
            )
        lookup.assert_not_called()
        assert result.evaluated_workflow_ids() == {self.alert.id}

    def test_group_event_keeps_type_agnostic_detector_lookup(self) -> None:
        group, _, event = self.create_group_event()
        hidden = self.create_workflow(type=WorkflowType.SEER_INVESTIGATION)
        self.create_detector_workflow(detector=self.detector, workflow=hidden)
        with (
            self.feature("organizations:workflow-engine-activity-workflows"),
            patch(
                "sentry.workflow_engine.processors.workflow.get_activity_workflows_by_organization"
            ) as lookup,
        ):
            result = process_workflows(
                DelayedWorkflowClient(),
                WorkflowEventData(event=event, group=group),
                FROZEN_TIME,
                detector=self.detector,
            )
        lookup.assert_not_called()
        assert result.evaluated_workflow_ids() == {self.alert.id, hidden.id}

    def test_activity_unions_detector_and_organization_workflows(self) -> None:
        with self.feature("organizations:workflow-engine-activity-workflows"):
            result = process_workflows(
                DelayedWorkflowClient(), self.event_data, FROZEN_TIME, detector=self.detector
            )
        assert result.evaluated_workflow_ids() == {self.alert.id, self.inbox.id}

    def test_candidate_overlap_evaluates_once(self) -> None:
        self.create_detector_workflow(detector=self.detector, workflow=self.inbox)
        with (
            self.feature("organizations:workflow-engine-activity-workflows"),
            patch.object(
                Workflow,
                "evaluate_trigger_conditions",
                autospec=True,
                side_effect=Workflow.evaluate_trigger_conditions,
            ) as evaluate,
        ):
            result = process_workflows(
                DelayedWorkflowClient(), self.event_data, FROZEN_TIME, detector=self.detector
            )
        assert result.evaluated_workflow_ids() == {self.alert.id, self.inbox.id}
        assert [call.args[0].id for call in evaluate.call_args_list].count(self.inbox.id) == 1

    def test_flag_off_preserves_linked_inbox_workflows(self) -> None:
        self.create_detector_workflow(detector=self.detector, workflow=self.inbox)
        with self.feature({"organizations:workflow-engine-activity-workflows": False}):
            result = process_workflows(
                DelayedWorkflowClient(), self.event_data, FROZEN_TIME, detector=self.detector
            )
        assert result.evaluated_workflow_ids() == {self.alert.id, self.inbox.id}

    def test_activity_selection_does_not_require_detector_links(self) -> None:
        with self.feature("organizations:workflow-engine-activity-workflows"):
            assert select_workflows(self.event_data, [], None) == {self.inbox}

    @override_options(
        {"workflow_engine.group.type_id.disable_issue_stream_detector": [ErrorGroupType.type_id]}
    )
    def test_fallback_detector_does_not_contribute_alert_candidates(self) -> None:
        fallback = ensure_organization_activity_detector(self.organization.id)
        self.create_detector_workflow(detector=fallback, workflow=self.alert)
        with self.feature("organizations:workflow-engine-activity-workflows"):
            result = process_workflows(DelayedWorkflowClient(), self.event_data, FROZEN_TIME)
        assert result.detector_id == fallback.id
        assert result.evaluated_workflow_ids() == {self.inbox.id}

    @override_options(
        {
            "workflow_engine.all_projects_detectors.rollout-rate": 1.0,
            "workflow_engine.group.type_id.disable_issue_stream_detector": [ErrorGroupType.type_id],
        }
    )
    def test_all_projects_detector_alone_does_not_select_activity_alerts(self) -> None:
        detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(detector=detector, workflow=self.alert)
        activity = self.create_group_activity(
            group=self.group, type=ActivityType.SET_RESOLVED.value
        )
        event_data = WorkflowEventData(event=activity, group=self.group)
        with self.feature("organizations:workflow-engine-activity-workflows"):
            for supplied_detector in (None, detector):
                result = process_workflows(
                    DelayedWorkflowClient(), event_data, FROZEN_TIME, detector=supplied_detector
                )
                assert result.evaluated_workflow_ids() == {self.inbox.id}

    @override_options(
        {"workflow_engine.group.type_id.disable_issue_stream_detector": [ErrorGroupType.type_id]}
    )
    def test_missing_candidates_do_not_provision_a_detector(self) -> None:
        self.inbox.update(enabled=False)
        with self.feature("organizations:workflow-engine-activity-workflows"):
            result = process_workflows(DelayedWorkflowClient(), self.event_data, FROZEN_TIME)
        assert result.outcome == WorkflowEvaluationOutcome.NO_WORKFLOWS
        assert result.detector_id is None

    def test_lookup_does_not_match_activity_kinds(self) -> None:
        for activity_type in (ActivityType.NOTE, ActivityType.SEER_PR_READY_FOR_REVIEW):
            activity = self.create_group_activity(group=self.group, type=activity_type.value)
            event_data = WorkflowEventData(event=activity, group=self.group)
            with self.feature("organizations:workflow-engine-activity-workflows"):
                assert select_workflows(event_data, {self.detector}, None) == {
                    self.alert,
                    self.inbox,
                }

    def test_route_is_independent_of_inbox_recording_and_ui(self) -> None:
        with self.feature(
            {
                "organizations:workflow-engine-activity-workflows": False,
                "organizations:universal-inbox": True,
                "organizations:universal-inbox-recording": True,
            }
        ):
            assert select_workflows(self.event_data, {self.detector}, None) == {self.alert}
        with self.feature(
            {
                "organizations:workflow-engine-activity-workflows": True,
                "organizations:universal-inbox": False,
                "organizations:universal-inbox-recording": False,
            }
        ):
            assert select_workflows(self.event_data, {self.detector}, None) == {
                self.alert,
                self.inbox,
            }
        # Disabling the gate takes effect even though the candidate cache is warm.
        with self.feature({"organizations:workflow-engine-activity-workflows": False}):
            assert select_workflows(self.event_data, {self.detector}, None) == {self.alert}

    def test_groupless_selection_extension(self) -> None:
        source = OrganizationEvent(organization_id=self.organization.id, event_id=uuid4())
        event_data = WorkflowEventData(event=source, organization=self.organization)
        with self.feature("organizations:workflow-engine-activity-workflows"):
            assert get_activity_workflows(event_data, None) == {self.inbox}
        with self.feature({"organizations:workflow-engine-activity-workflows": False}):
            assert get_activity_workflows(event_data, None) == set()


class TestEvaluateWorkflowTriggers(BaseWorkflowTest):
    def setUp(self) -> None:
        (
            self.workflow,
            self.detector,
            self.detector_workflow,
            self.workflow_triggers,
        ) = self.create_detector_and_workflow(organization=self.organization)

        occurrence = self.build_occurrence(evidence_data={"detector_id": self.detector.id})
        self.group, self.event, self.group_event = self.create_group_event(
            occurrence=occurrence,
        )
        self.event_data = WorkflowEventData(event=self.group_event, group=self.group)
        self.event_start_time = timezone.now()

    def test_workflow_trigger(self) -> None:
        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, self.event_start_time
        )
        assert set(triggered_workflows.keys()) == {self.workflow}

    def test_workflow_trigger__no_conditions(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.conditions.all().delete()

        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, self.event_start_time
        )
        assert set(triggered_workflows.keys()) == {self.workflow}

    def test_no_workflow_trigger(self) -> None:
        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            set(), self.event_data, self.event_start_time
        )
        assert not triggered_workflows

    def test_workflow_many_filters(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)

        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_CREATED_BY_DETECTOR,
            comparison=self.detector.id,
            condition_result=75,
        )

        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, self.event_start_time
        )
        assert set(triggered_workflows.keys()) == {self.workflow}

    def test_workflow_filtered_out(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)

        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_CREATED_BY_DETECTOR,
            comparison=self.detector.id + 1,
        )

        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, self.event_start_time
        )
        assert not triggered_workflows

    def test_many_workflows(self) -> None:
        workflow_two, _, _, _ = self.create_detector_and_workflow(name_prefix="two")
        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            {self.workflow, workflow_two}, self.event_data, self.event_start_time
        )

        assert set(triggered_workflows.keys()) == {self.workflow, workflow_two}

    @patch.object(get_data_conditions_for_group, "batch")
    def test_batched_data_condition_lookup_is_used(self, mock_batch: MagicMock) -> None:
        workflow_two, _, _, _ = self.create_detector_and_workflow(name_prefix="two")

        assert self.workflow.when_condition_group
        assert workflow_two.when_condition_group
        # Mock the batch method to return the expected data
        mock_batch.return_value = [
            list(self.workflow.when_condition_group.conditions.all()),
            list(workflow_two.when_condition_group.conditions.all()),
        ]

        # Evaluate workflows with batching
        workflows = {self.workflow, workflow_two}
        evaluate_workflow_triggers(workflows, self.event_data, self.event_start_time)

        # Verify batch was called once with the correct DCG IDs
        mock_batch.assert_called_once()
        call_args = mock_batch.call_args[0][0]

        expected_dcg_ids = {
            self.workflow.when_condition_group_id,
            workflow_two.when_condition_group_id,
        }
        actual_dcg_ids = {args[0] for args in call_args}

        assert actual_dcg_ids == expected_dcg_ids

    def test_delays_slow_conditions(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)

        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )

        triggered_workflows, queue_items_by_workflow_id, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, self.event_start_time
        )
        # no workflows are triggered because the slow conditions need to be evaluated
        assert triggered_workflows == {}
        # we return the list of items we may enqueue in the filtering function
        assert list(queue_items_by_workflow_id.keys()) == [self.workflow]

    def test_activity_update__slow_condition(self) -> None:
        # Setup slow conditions
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)

        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )

        # Create Activity update
        activity = Activity.objects.create(
            project=self.project,
            group=self.group,
            type=ActivityType.SET_RESOLVED.value,
        )
        self.event_data = WorkflowEventData(
            event=activity,
            group=self.group,
        )
        triggered_workflows, queue_items_by_workflow_id, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, self.event_start_time
        )

        # no workflows are triggered because the slow conditions need to be evaluated
        assert triggered_workflows == {}
        assert (
            not queue_items_by_workflow_id.keys()
        )  # TODO: implement evaluating slow conditions for activity updates


@freeze_time(FROZEN_TIME)
class TestTaintTracking(BaseWorkflowTest):
    def setUp(self) -> None:
        self.project = self.create_project(create_default_detectors=True)
        (
            self.workflow,
            self.detector,
            self.detector_workflow,
            self.workflow_triggers,
        ) = self.create_detector_and_workflow()

        occurrence = self.build_occurrence(evidence_data={"detector_id": self.detector.id})
        self.group, self.event, self.group_event = self.create_group_event(
            occurrence=occurrence, group_type_id=MetricIssue.type_id
        )
        self.event_data = WorkflowEventData(event=self.group_event, group=self.group)
        self.action_group, _ = self.create_workflow_action(self.workflow)

    def test_trigger_stats_excludes_triggered_workflows(self) -> None:
        _, _, stats, _ = evaluate_workflow_triggers({self.workflow}, self.event_data, FROZEN_TIME)
        assert stats == EvaluationStats(tainted=0, untainted=0)

    def test_trigger_stats_untainted_not_triggered(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.conditions.all().delete()
        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_CREATED_BY_DETECTOR,
            comparison=self.detector.id + 1,
        )

        triggered_workflows, _, stats, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, FROZEN_TIME
        )
        assert triggered_workflows == {}
        assert stats == EvaluationStats(tainted=0, untainted=1)

    @patch("sentry.workflow_engine.processors.data_condition_group.process_data_condition_group")
    def test_trigger_stats_tainted_not_triggered(self, mock_process: MagicMock) -> None:
        mock_process.return_value = (
            DataConditionGroupEvaluation(
                result=False,
                triggered=False,
                data={"condition_evaluations": [], "logic_type": DataConditionGroup.Type.ANY},
                error=ERR,
            ),
            [],
        )

        triggered_workflows, _, stats, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, FROZEN_TIME
        )
        assert triggered_workflows == {}
        assert stats == EvaluationStats(tainted=1, untainted=0)

    def test_action_filter_stats_from_trigger_result(self) -> None:
        _, _, stats, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )
        assert stats == EvaluationStats(tainted=0, untainted=1)

        _, _, stats, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval(error=ERR)}, self.event_data, {}, FROZEN_TIME
        )
        assert stats == EvaluationStats(tainted=1, untainted=0)

    @patch("sentry.workflow_engine.processors.workflow.process_data_condition_group")
    def test_action_filter_stats_tainted_from_action_filter(self, mock_process: MagicMock) -> None:
        mock_process.return_value = (
            DataConditionGroupEvaluation(
                result=False,
                triggered=False,
                data={"condition_evaluations": [], "logic_type": DataConditionGroup.Type.ANY},
                error=ERR,
            ),
            [],
        )

        _, _, stats, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )
        assert stats == EvaluationStats(tainted=1, untainted=0)

    def test_action_filter_stats_excludes_delayed_workflows(self) -> None:
        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1d", "value": 7},
        )

        _, queue_items, stats, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )
        assert self.workflow in queue_items
        assert stats == EvaluationStats(tainted=0, untainted=0)

    def test_evaluation_stats_add(self) -> None:
        a = EvaluationStats(tainted=1, untainted=2)
        b = EvaluationStats(tainted=3, untainted=4)
        assert a + b == EvaluationStats(tainted=4, untainted=6)


@freeze_time(FROZEN_TIME)
class TestWorkflowEnqueuing(BaseWorkflowTest):
    buffer_timestamp = (FROZEN_TIME + timedelta(seconds=1)).timestamp()

    def setUp(self) -> None:
        self.project = self.create_project(create_default_detectors=True)
        (
            self.workflow,
            self.detector,
            self.detector_workflow,
            self.workflow_triggers,
        ) = self.create_detector_and_workflow()

        occurrence = self.build_occurrence(evidence_data={"detector_id": self.detector.id})
        self.group, self.event, self.group_event = self.create_group_event(
            occurrence=occurrence, group_type_id=MetricIssue.type_id
        )
        self.event_data = WorkflowEventData(event=self.group_event, group=self.group)
        self.action_group, _ = self.create_workflow_action(self.workflow)

        self.batch_client = DelayedWorkflowClient()

    def test_enqueues_workflow_all_logic_type(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)
        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )

        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, FROZEN_TIME
        )
        assert not triggered_workflows

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        project_ids = self.batch_client.get_project_ids(
            min=0,
            max=self.buffer_timestamp,
        )
        assert list(project_ids.keys()) == [self.project.id]

    def test_enqueues_workflow_any_logic_type(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.conditions.all().delete()

        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )
        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.REGRESSION_EVENT,  # fast condition, does not pass
            comparison=True,
            condition_result=True,
        )

        triggered_workflows, _, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, FROZEN_TIME
        )
        assert not triggered_workflows

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        project_ids = self.batch_client.get_project_ids(
            min=0,
            max=self.buffer_timestamp,
        )
        assert list(project_ids.keys()) == [self.project.id]

    def test_skips_enqueuing_any(self) -> None:
        # skips slow conditions if the condition group evaluates to True without evaluating them
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT
        )

        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )

        triggered_workflows, queue_items_by_workflow_id, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, FROZEN_TIME
        )
        assert set(triggered_workflows.keys()) == {self.workflow}
        assert not queue_items_by_workflow_id

    def test_skips_enqueuing_all(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.conditions.all().delete()
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)

        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )
        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.REGRESSION_EVENT,  # fast condition, does not pass
            comparison=True,
            condition_result=True,
        )

        triggered_workflows, queue_items_by_workflow_id, _, _ = evaluate_workflow_triggers(
            {self.workflow}, self.event_data, FROZEN_TIME
        )
        assert not triggered_workflows
        assert not queue_items_by_workflow_id

    def test_enqueues_with_when_and_if_slow_conditions(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)
        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )

        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        project_ids = self.batch_client.get_project_ids(
            min=0,
            max=self.buffer_timestamp,
        )
        assert list(project_ids.keys()) == [self.project.id]

    def test_enqueues_event_if_meets_fast_conditions(self) -> None:
        assert self.workflow.when_condition_group
        self.workflow.when_condition_group.update(logic_type=DataConditionGroup.Type.ALL)
        self.create_data_condition(
            condition_group=self.workflow.when_condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={
                "interval": "1h",
                "value": 100,
            },
            condition_result=True,
        )

        tag_condition = self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.TAGGED_EVENT,
            comparison={"key": "hello", "value": "world", "match": "eq"},
            condition_result=True,
        )

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        project_ids = self.batch_client.get_project_ids(
            min=0,
            max=self.buffer_timestamp,
        )
        assert not project_ids

        # enqueue if the tag condition is met
        tag_condition.update(comparison={"key": "level", "value": "error", "match": "eq"})

        process_workflows(self.batch_client, self.event_data, FROZEN_TIME)

        project_ids = self.batch_client.get_project_ids(
            min=0,
            max=self.buffer_timestamp,
        )
        assert list(project_ids.keys()) == [self.project.id]


@freeze_time(FROZEN_TIME)
class TestEvaluateWorkflowActionFilters(BaseWorkflowTest):
    def setUp(self) -> None:
        (
            self.workflow,
            self.detector,
            self.detector_workflow,
            self.workflow_triggers,
        ) = self.create_detector_and_workflow()

        self.action_group, self.action = self.create_workflow_action(workflow=self.workflow)
        self.issue_stream_detector = self.create_detector(
            project=self.project,
            type=IssueStreamGroupType.slug,
        )

        self.group, self.event, self.group_event = self.create_group_event(
            occurrence=self.build_occurrence(evidence_data={"detector_id": self.detector.id}),
            group_type_id=MetricIssue.type_id,
        )
        self.event_data = WorkflowEventData(event=self.group_event, group=self.group)
        self.batch_client = DelayedWorkflowClient()

    @patch("sentry.utils.metrics.incr")
    @patch("sentry.workflow_engine.tasks.utils.IssueOccurrence.fetch")
    @patch("sentry.workflow_engine.processors.action.Action.trigger")
    def test_metrics_issue_dual_processing_metrics(
        self, mock_trigger: MagicMock, mock_fetch: MagicMock, mock_incr: MagicMock
    ) -> None:
        mock_fetch.return_value = self.group_event.occurrence

        with self.tasks():
            process_workflows(self.batch_client, self.event_data, FROZEN_TIME)
        mock_incr.assert_any_call(
            "workflow_engine.tasks.trigger_action_task_started",
            tags={
                "detector_type": self.detector.type,
                "action_type": "slack",
            },
            sample_rate=1.0,
        )
        mock_trigger.assert_called_once()

    def test_basic__no_filter(self) -> None:
        triggered_action_filters, _, _, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )
        assert set(triggered_action_filters) == {self.action_group}

    def test_basic__with_filter__passes(self) -> None:
        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_SEEN_COUNT,
            comparison=1,
            condition_result=True,
        )

        triggered_action_filters, _, _, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )
        assert set(triggered_action_filters) == {self.action_group}

    def test_basic__with_filter__filtered(self) -> None:
        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_CREATED_BY_DETECTOR,
            comparison=self.detector.id + 1,
        )

        triggered_action_filters, _, _, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )
        assert not triggered_action_filters

    def test_with_slow_conditions(self) -> None:
        self.action_group.logic_type = DataConditionGroup.Type.ALL

        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1d", "value": 7},
        )

        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_SEEN_COUNT,
            comparison=1,
            condition_result=True,
        )
        self.action_group.save()

        triggered_action_filters, _, _, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )

        assert self.action_group.conditions.count() == 2

        assert not triggered_action_filters

    @patch.object(get_data_conditions_for_group, "batch")
    def test_batched_data_condition_lookup_for_action_filters(self, mock_batch: MagicMock) -> None:
        workflow_two, _, _, _ = self.create_detector_and_workflow(name_prefix="two")
        action_group_two, action_two = self.create_workflow_action(workflow=workflow_two)

        mock_batch.return_value = [
            list(self.action_group.conditions.all()),
            list(action_group_two.conditions.all()),
        ]

        workflows = {
            self.workflow: _triggered_when_eval(),
            workflow_two: _triggered_when_eval(),
        }
        evaluate_workflows_action_filters(workflows, self.event_data, {}, FROZEN_TIME)

        mock_batch.assert_called_once()
        call_args = mock_batch.call_args[0][0]

        expected_dcg_ids = {self.action_group.id, action_group_two.id}
        actual_dcg_ids = {args[0] for args in call_args}

        assert actual_dcg_ids == expected_dcg_ids

    def test_activity__with_slow_conditions(self) -> None:
        self.action_group.logic_type = DataConditionGroup.Type.ALL

        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1d", "value": 7},
        )

        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_SEEN_COUNT,
            comparison=1,
            condition_result=True,
        )
        self.action_group.save()

        activity = Activity.objects.create(
            project=self.project,
            group=self.group,
            type=ActivityType.SET_RESOLVED.value,
        )
        self.event_data = WorkflowEventData(
            event=activity,
            group=self.group,
        )

        _, queue_items, _, _ = evaluate_workflows_action_filters(
            {self.workflow: _triggered_when_eval()}, self.event_data, {}, FROZEN_TIME
        )

        assert not queue_items

    def test_enqueues_when_slow_conditions(self) -> None:
        assert isinstance(self.event_data.event, GroupEvent)
        queue_items_by_workflow_id = {
            self.workflow: DelayedWorkflowItem(
                workflow=self.workflow,
                event=self.event_data.event,
                delayed_when_group_id=self.workflow.when_condition_group_id,
                delayed_if_group_ids=[],
                passing_if_group_ids=[],
                timestamp=timezone.now(),
            )
        }

        triggered_action_filters, queue_items, _, _ = evaluate_workflows_action_filters(
            {}, self.event_data, queue_items_by_workflow_id, FROZEN_TIME
        )
        assert not triggered_action_filters

        enqueue_workflows(self.batch_client, queue_items)

        project_ids = self.batch_client.get_project_ids(
            min=0,
            max=timezone.now().timestamp(),
        )
        assert list(project_ids.keys()) == [self.project.id]


class TestEnqueueWorkflows(BaseWorkflowTest):
    def setUp(self) -> None:
        self.data_condition_group = self.create_data_condition_group()
        self.condition = self.create_data_condition(condition_group=self.data_condition_group)
        self.workflow = self.create_workflow(when_condition_group=self.data_condition_group)

        self.workflow_filter_group = self.create_data_condition_group()
        self.create_workflow_data_condition_group(
            workflow=self.workflow,
            condition_group=self.workflow_filter_group,
        )

        self.slow_workflow_filter_group = self.create_data_condition_group()
        self.create_workflow_data_condition_group(
            workflow=self.workflow,
            condition_group=self.slow_workflow_filter_group,
        )
        self.create_data_condition(
            condition_group=self.slow_workflow_filter_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1d", "value": 7},
        )

        _, self.event, self.group_event = self.create_group_event()
        self.workflow_event_data = WorkflowEventData(
            event=self.group_event,
            group=self.group_event.group,
        )

    def test_enqueue_workflows__adds_to_workflow_engine_buffer(self) -> None:
        batch_client = Mock(spec=DelayedWorkflowClient)
        enqueue_workflows(
            batch_client,
            {
                self.workflow: DelayedWorkflowItem(
                    self.workflow,
                    self.group_event,
                    self.workflow.when_condition_group_id,
                    [self.slow_workflow_filter_group.id],
                    [self.workflow_filter_group.id],
                    timestamp=timezone.now(),
                )
            },
        )

        batch_client.add_project_ids.assert_called_once_with(
            [self.group_event.project_id],
        )

    def test_enqueue_workflow__adds_to_workflow_engine_set(self) -> None:
        current_time = timezone.now()
        workflow_filter_group_2 = self.create_data_condition_group()
        self.create_workflow_data_condition_group(
            workflow=self.workflow,
            condition_group=workflow_filter_group_2,
        )

        slow_workflow_filter_group_2 = self.create_data_condition_group()
        self.create_workflow_data_condition_group(
            workflow=self.workflow,
            condition_group=slow_workflow_filter_group_2,
        )
        self.create_data_condition(
            condition_group=slow_workflow_filter_group_2,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1d", "value": 7},
        )
        batch_client = Mock(spec=DelayedWorkflowClient)
        enqueue_workflows(
            batch_client,
            {
                self.workflow: DelayedWorkflowItem(
                    self.workflow,
                    self.group_event,
                    self.workflow.when_condition_group_id,
                    [self.slow_workflow_filter_group.id, slow_workflow_filter_group_2.id],
                    [self.workflow_filter_group.id, workflow_filter_group_2.id],
                    timestamp=current_time,
                )
            },
        )

        slow_condition_group_ids = ",".join(
            str(id) for id in [self.slow_workflow_filter_group.id, slow_workflow_filter_group_2.id]
        )
        passing_condition_group_ids = ",".join(
            str(id) for id in [self.workflow_filter_group.id, workflow_filter_group_2.id]
        )
        batch_client.for_project.assert_called_once_with(self.group_event.project_id)
        batch_client.for_project.return_value.push_to_hash.assert_called_once_with(
            batch_key=None,
            data={
                f"{self.workflow.id}:{self.group_event.group_id}:{self.workflow.when_condition_group_id}:{slow_condition_group_ids}:{passing_condition_group_ids}": json.dumps(
                    {
                        "event_id": self.event.event_id,
                        "occurrence_id": self.group_event.occurrence_id,
                        "timestamp": current_time,
                    }
                )
            },
        )


class TestActivityTypeInWorkflowEvaluation(BaseWorkflowTest):
    def setUp(self) -> None:
        self.detector = self.create_all_projects_detector(self.organization)
        self.condition_group = self.create_data_condition_group(
            logic_type=DataConditionGroup.Type.ANY_SHORT_CIRCUIT
        )
        self.create_data_condition(
            condition_group=self.condition_group,
            type=Condition.ACTIVITY_TYPE_IN,
            comparison=["issue.assigned"],
            condition_result=True,
        )
        self.workflow = self.create_workflow(when_condition_group=self.condition_group)
        self.action_group, self.action = self.create_workflow_action(self.workflow)
        self.activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.ASSIGNED.value,
            data={"assignee": str(self.user.id), "assigneeType": "user"},
        )

    def test_activity_evaluates_without_group(self) -> None:
        _, action_groups, delayed_items = _evaluate_workflows(
            {self.workflow},
            WorkflowEventData(event=self.activity, organization=self.organization),
            FROZEN_TIME,
            detector=self.detector,
        )
        assert action_groups == {self.action_group}
        assert delayed_items == {}

    def test_nonmatching_activity_stops_workflow(self) -> None:
        activity = self.create_group_activity(group=self.group, type=ActivityType.UNASSIGNED.value)
        _, action_groups, delayed_items = _evaluate_workflows(
            {self.workflow},
            WorkflowEventData(event=activity, group=self.group),
            FROZEN_TIME,
            detector=self.detector,
        )
        assert action_groups == set()
        assert delayed_items == {}

    def test_unsupported_organization_event_is_clean_nonmatch(self) -> None:
        source = OrganizationEvent(organization_id=self.organization.id, event_id=uuid4())
        evaluation, action_groups, delayed_items = _evaluate_workflows(
            {self.workflow},
            WorkflowEventData(event=source, organization=self.organization),
            FROZEN_TIME,
            detector=self.detector,
        )
        assert action_groups == set()
        assert delayed_items == {}
        assert evaluation.evaluations[self.workflow.id].outcome != WorkflowEvaluationOutcome.ERROR


class TestOrganizationWorkflowEvaluation(BaseWorkflowTest):
    def setUp(self) -> None:
        self.source = OrganizationEvent(organization_id=self.organization.id, event_id=uuid4())
        self.event_data = WorkflowEventData(event=self.source, organization=self.organization)
        self.detector = self.create_all_projects_detector(self.organization)
        self.workflow = self.create_workflow()
        self.action_group, self.action = self.create_workflow_action(self.workflow)

    def test_evaluates_without_issue_context(self) -> None:
        trigger_group = self.create_data_condition_group()
        self.create_data_condition(
            condition_group=trigger_group,
            type=Condition.EVERY_EVENT,
            comparison=True,
            condition_result=True,
        )
        self.workflow.update(when_condition_group=trigger_group)
        previous_context = WorkflowEventContext.get()
        with (
            patch(
                "sentry.workflow_engine.processors.workflow.get_detectors_for_event_data"
            ) as lookup,
            patch(
                "sentry.workflow_engine.processors.workflow._get_environment_by_group"
            ) as environment,
        ):
            evaluation, action_groups, delayed_items = _evaluate_workflows(
                {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
            )
        lookup.assert_not_called()
        environment.assert_not_called()
        assert WorkflowEventContext.get() is previous_context
        assert action_groups == {self.action_group}
        assert delayed_items == {}
        assert evaluation.outcome == WorkflowEvaluationOutcome.COMPLETED
        result = evaluation.with_triggered_actions(
            [self.action], {self.action.id: self.workflow.id}
        )
        artifact = result.evaluation_artifacts()[0]
        assert artifact.event_id == self.source.event_id.hex
        assert artifact.group_id is None
        assert artifact.project_id is None
        assert artifact.detector_id == self.detector.id
        assert artifact.detector_type == self.detector.type
        assert artifact.triggered_action_ids == [self.action.id]
        assert artifact.error is None
        # Logging must remain usable without a project; EAP requires a real project.
        with (
            self.options({"workflow_engine.evaluation_log_sample_rate": 1.0}),
            patch("sentry.workflow_engine.processors.evaluations.logging.logger.info") as log,
        ):
            LoggingEmitter().send(self.organization, result)
        assert log.call_args.kwargs["extra"]["organization_id"] == self.organization.id
        assert log.call_args.kwargs["extra"]["event_id"] == self.source.event_id.hex
        with patch(
            "sentry.workflow_engine.processors.evaluations.eap._produce_trace_item"
        ) as produce:
            EAPEmitter().send(self.organization, result)
        produce.assert_not_called()

    def test_excludes_other_organizations_and_unknown_environments(self) -> None:
        foreign = self.create_workflow(organization=self.create_organization())
        environment_workflow = self.create_workflow(environment=self.create_environment())
        disabled = self.create_workflow(enabled=False)
        evaluation, action_groups, _ = _evaluate_workflows(
            {self.workflow, foreign, environment_workflow, disabled},
            self.event_data,
            FROZEN_TIME,
            detector=self.detector,
        )
        assert evaluation.evaluated_workflow_ids() == {self.workflow.id}
        assert action_groups == {self.action_group}

    def test_evaluates_event_condition(self) -> None:
        class OrganizationEventCondition(WorkflowTriggerDataConditionHandler):
            comparison_json_schema = {"type": "string"}

            @staticmethod
            def evaluate_value(event_data: WorkflowEventData, comparison: object) -> bool:
                return event_data.event_id == comparison

        # Reuse an enum member because Condition cannot be extended in tests.
        with patch.dict(
            condition_handler_registry.registrations, {Condition.LEVEL: OrganizationEventCondition}
        ):
            trigger_group = self.create_data_condition_group()
            condition = self.create_data_condition(
                condition_group=trigger_group,
                type=Condition.LEVEL,
                comparison=self.source.event_id.hex,
                condition_result=True,
            )
            self.workflow.update(when_condition_group=trigger_group)
            matching, matching_action_groups, _ = _evaluate_workflows(
                {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
            )
            assert matching_action_groups == {self.action_group}
            assert matching.evaluations[self.workflow.id].error is None

            condition.update(comparison=uuid4().hex)
            nonmatching, nonmatching_action_groups, _ = _evaluate_workflows(
                {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
            )
            assert nonmatching_action_groups == set()
            assert not nonmatching.evaluations[self.workflow.id].triggered
            assert nonmatching.evaluations[self.workflow.id].error is None

    def test_issue_only_trigger_in_none_group_preserves_tainted_match(self) -> None:
        condition_group = self.create_data_condition_group(logic_type=DataConditionGroup.Type.NONE)
        self.create_data_condition(
            condition_group=condition_group,
            type=Condition.ISSUE_PRIORITY_EQUALS,
            comparison=PriorityLevel.HIGH,
            condition_result=True,
        )
        self.workflow.update(when_condition_group=condition_group)
        evaluation, action_groups, _ = _evaluate_workflows(
            {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
        )
        # NONE still matches when its condition fails to evaluate; the error is retained.
        assert action_groups == {self.action_group}
        workflow_evaluation = evaluation.evaluations[self.workflow.id]
        assert workflow_evaluation.triggered
        assert workflow_evaluation.error == ConditionError(
            msg="This operation requires an issue group"
        )
        assert workflow_evaluation.outcome == WorkflowEvaluationOutcome.ERROR

    def test_slow_trigger_requires_group_event_unless_fast_result_is_conclusive(self) -> None:
        condition_group = self.create_data_condition_group(logic_type=DataConditionGroup.Type.ANY)
        self.create_data_condition(
            condition_group=condition_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1h", "value": 100},
            condition_result=True,
        )
        self.workflow.update(when_condition_group=condition_group)
        evaluation, action_groups, delayed_items = _evaluate_workflows(
            {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
        )
        assert action_groups == set()
        assert delayed_items == {}
        workflow_evaluation = evaluation.evaluations[self.workflow.id]
        assert not workflow_evaluation.triggered
        assert workflow_evaluation.error == ConditionError(
            msg="Slow conditions require a GroupEvent"
        )
        assert workflow_evaluation.outcome == WorkflowEvaluationOutcome.ERROR

        self.create_data_condition(
            condition_group=condition_group,
            type=Condition.EVERY_EVENT,
            comparison=True,
            condition_result=True,
        )
        evaluation, action_groups, delayed_items = _evaluate_workflows(
            {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
        )
        assert action_groups == {self.action_group}
        assert delayed_items == {}
        assert evaluation.evaluations[self.workflow.id].triggered
        assert evaluation.evaluations[self.workflow.id].error is None

    def test_issue_only_action_filter_records_missing_group_error(self) -> None:
        self.action_group.update(logic_type=DataConditionGroup.Type.ANY)
        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.ISSUE_PRIORITY_EQUALS,
            comparison=PriorityLevel.HIGH,
            condition_result=True,
        )
        evaluation, action_groups, _ = _evaluate_workflows(
            {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
        )
        assert action_groups == set()
        workflow_evaluation = evaluation.evaluations[self.workflow.id]
        filter_evaluation = workflow_evaluation.data["filter_group_evals"][0]
        assert not filter_evaluation.triggered
        assert filter_evaluation.error == ConditionError(
            msg="This operation requires an issue group"
        )
        assert workflow_evaluation.outcome == WorkflowEvaluationOutcome.ERROR

    def test_slow_filter_requires_group_event_unless_fast_result_is_conclusive(self) -> None:
        self.action_group.update(logic_type=DataConditionGroup.Type.ANY)
        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVENT_FREQUENCY_COUNT,
            comparison={"interval": "1h", "value": 100},
            condition_result=True,
        )
        evaluation, action_groups, delayed_items = _evaluate_workflows(
            {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
        )
        assert action_groups == set()
        assert delayed_items == {}
        workflow_evaluation = evaluation.evaluations[self.workflow.id]
        filter_evaluation = workflow_evaluation.data["filter_group_evals"][0]
        assert not filter_evaluation.triggered
        assert filter_evaluation.error == ConditionError(msg="Slow conditions require a GroupEvent")
        assert workflow_evaluation.outcome == WorkflowEvaluationOutcome.ERROR

        self.create_data_condition(
            condition_group=self.action_group,
            type=Condition.EVERY_EVENT,
            comparison=True,
            condition_result=True,
        )
        evaluation, action_groups, delayed_items = _evaluate_workflows(
            {self.workflow}, self.event_data, FROZEN_TIME, detector=self.detector
        )
        assert action_groups == {self.action_group}
        assert delayed_items == {}
        assert evaluation.evaluations[self.workflow.id].error is None

    def test_requires_matching_explicit_organization(self) -> None:
        previous_context = WorkflowEventContext.get()
        with pytest.raises(ValueError, match="explicit organization"):
            _evaluate_workflows(
                {self.workflow},
                replace(self.event_data, organization=None),
                FROZEN_TIME,
                detector=self.detector,
            )
        with pytest.raises(ValueError, match="same organization"):
            _evaluate_workflows(
                {self.workflow},
                replace(self.event_data, organization=self.create_organization()),
                FROZEN_TIME,
                detector=self.detector,
            )
        assert WorkflowEventContext.get() is previous_context
