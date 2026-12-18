from typing import Any
from unittest import mock

import pytest
from google.api_core.exceptions import RetryError
from rediscluster.exceptions import RedisClusterException
from sentry_protos.taskbroker.v1.taskbroker_pb2 import RetryState, TaskActivation
from sentry_sdk import traces
from taskbroker_client.state import clear_current_task, set_current_task

from sentry.eventstream.base import GroupState
from sentry.incidents.grouptype import MetricIssue
from sentry.issues.status_change_consumer import process_status_change_message, update_status
from sentry.issues.status_change_message import StatusChangeMessageData
from sentry.models.activity import Activity
from sentry.models.group import GroupStatus
from sentry.models.groupenvironment import GroupEnvironment
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode_of
from sentry.types.activity import ActivityType
from sentry.workflow_engine.models import DataConditionGroup
from sentry.workflow_engine.processors.evaluations import (
    DataConditionGroupEvaluation,
    WorkflowEvaluationOutcome,
)
from sentry.workflow_engine.processors.workflow import EvaluationStats
from sentry.workflow_engine.tasks.delayed_workflows import process_delayed_workflows
from sentry.workflow_engine.tasks.utils import fetch_event
from sentry.workflow_engine.tasks.workflows import (
    process_workflow_activity,
    process_workflows_event,
)
from sentry.workflow_engine.types import WorkflowEventData


class FetchEventTests(TestCase):
    def test_fetch_event_retries_on_retry_error(self) -> None:
        event_id = "test_event_id"
        project_id = self.project.id

        # Mock nodestore to fail with RetryError twice, then succeed
        with mock.patch("sentry.workflow_engine.tasks.utils.nodestore.backend.get") as mock_get:
            mock_get.side_effect = [
                RetryError("retry", None),
                RetryError("retry", None),
                {"data": "test"},
            ]

            result = fetch_event(event_id, project_id)

            # Should have been called 3 times (2 failures + 1 success)
            assert mock_get.call_count == 3
            assert result is not None


@pytest.mark.parametrize(
    ("retry_state", "error_type", "should_retry"),
    [
        pytest.param(
            RetryState(attempts=0, max_attempts=3), RedisClusterException, True, id="first"
        ),
        pytest.param(
            RetryState(attempts=2, max_attempts=3), RedisClusterException, False, id="final"
        ),
        pytest.param(
            RetryState(attempts=2, max_attempts=4), RedisClusterException, False, id="stale-budget"
        ),
        pytest.param(RetryState(attempts=0, max_attempts=3), RuntimeError, True, id="non-redis"),
    ],
)
def test_process_workflows_event_defers_to_worker(
    request: pytest.FixtureRequest,
    retry_state: RetryState,
    error_type: type[Exception],
    should_retry: bool,
) -> None:
    set_current_task(TaskActivation(retry_state=retry_state))
    request.addfinalizer(clear_current_task)

    error = error_type("workflow failed")
    with (
        mock.patch("sentry.workflow_engine.tasks.workflows.build_workflow_event_data_from_event"),
        mock.patch(
            "sentry.workflow_engine.processors.workflow.process_workflows", side_effect=error
        ),
        mock.patch("sentry.utils.exceptions.sentry_sdk.capture_exception") as capture_exception,
        pytest.raises(error_type) as exc_info,
    ):
        process_workflows_event(
            event_id="event-id",
            group_id=1,
            occurrence_id=None,
            group_state=GroupState(
                id=1, is_new=True, is_regression=False, is_new_group_environment=False
            ),
            has_escalated=False,
        )

    assert exc_info.value is error
    capture_exception.assert_not_called()
    retry = process_workflows_event.retry
    assert retry is not None
    assert retry.should_retry(retry_state, exc_info.value) is should_retry


@pytest.mark.parametrize(
    ("task", "expected_captures"),
    [pytest.param(None, 1, id="direct"), pytest.param(mock.sentinel.task, 0, id="worker")],
)
def test_delayed_workflow_redis_failure_capture(task: object, expected_captures: int) -> None:
    with (
        mock.patch(
            "sentry.workflow_engine.tasks.delayed_workflows.current_task", return_value=task
        ),
        mock.patch(
            "sentry.workflow_engine.processors.delayed_workflow.process_delayed_workflows",
            side_effect=RedisClusterException,
        ),
        mock.patch("sentry.utils.exceptions.sentry_sdk.capture_exception") as capture,
        pytest.raises(RedisClusterException),
    ):
        process_delayed_workflows(project_id=1)

    assert capture.call_count == expected_captures


class TestProcessWorkflowActivity(TestCase):
    def setUp(self) -> None:
        self.group = self.create_group(project=self.project, type=MetricIssue.type_id)
        self.activity = Activity(
            project=self.project,
            group=self.group,
            type=ActivityType.SET_RESOLVED.value,
            data={"fingerprint": ["test_fingerprint"]},
        )
        self.activity.save()
        self.detector = self.create_detector(type=MetricIssue.slug)

    def test_activity_redis_failure_reaches_worker_without_capture(self) -> None:
        with (
            mock.patch("sentry.workflow_engine.tasks.workflows.current_task"),
            mock.patch(
                "sentry.workflow_engine.processors.workflow.process_workflows",
                side_effect=RedisClusterException,
            ),
            mock.patch("sentry.utils.exceptions.sentry_sdk.capture_exception") as capture,
            pytest.raises(RedisClusterException),
        ):
            process_workflow_activity(
                activity_id=self.activity.id, group_id=self.group.id, detector_id=self.detector.id
            )

        capture.assert_not_called()

    @mock.patch("sentry.workflow_engine.processors.workflow.process_workflows")
    def test_mismatched_group_is_not_processed(self, process: mock.MagicMock) -> None:
        other_group = self.create_group(project=self.project)
        process_workflow_activity(self.activity.id, other_group.id, self.detector.id)
        process.assert_not_called()

    @mock.patch("sentry.workflow_engine.processors.workflow.process_workflows")
    def test_optional_detector_message_honors_gate(self, process: mock.MagicMock) -> None:
        process_workflow_activity(self.activity.id, self.group.id, detector_id=None)
        process.assert_not_called()

    @override_options({"workflow_engine.evaluation_log_sample_rate": 1.0})
    @mock.patch("sentry.workflow_engine.processors.evaluations.logging.logger")
    def test_process_workflow_activity__no_workflows(self, mock_logger: mock.MagicMock) -> None:
        with mock.patch(
            "sentry.workflow_engine.processors.workflow.evaluate_workflow_triggers",
            return_value=set(),
        ) as mock_evaluate:
            process_workflow_activity(
                activity_id=self.activity.id,
                group_id=self.group.id,
                detector_id=self.detector.id,
            )
            # Short-circuit evaluation, no workflows associated
            assert mock_evaluate.call_count == 0

            mock_logger.info.assert_called_once()
            assert mock_logger.info.call_args.args == (
                "workflow_engine.process_workflows.evaluation",
            )
            artifact = mock_logger.info.call_args.kwargs["extra"]
            assert artifact["outcome"] == WorkflowEvaluationOutcome.NO_WORKFLOWS

    @override_options({"workflow_engine.evaluation_log_sample_rate": 1.0})
    @mock.patch("sentry.workflow_engine.processors.workflow.evaluate_workflow_triggers")
    @mock.patch(
        "sentry.workflow_engine.processors.workflow.evaluate_workflows_action_filters",
        return_value=(set(), {}, EvaluationStats(), {}),
    )
    @mock.patch("sentry.workflow_engine.processors.evaluations.logging.logger")
    def test_process_workflow_activity__workflows__no_actions(
        self,
        mock_logger: mock.MagicMock,
        mock_eval_actions: mock.MagicMock,
        mock_evaluate: mock.MagicMock,
    ) -> None:
        self.workflow = self.create_workflow(organization=self.organization)
        self.create_detector_workflow(
            detector=self.detector,
            workflow=self.workflow,
        )
        trigger_eval = DataConditionGroupEvaluation(
            result=False,
            triggered=False,
            data={"condition_evaluations": [], "logic_type": "any"},
        )
        mock_evaluate.return_value = ({}, {}, EvaluationStats(), {self.workflow: trigger_eval})

        process_workflow_activity(
            activity_id=self.activity.id,
            group_id=self.group.id,
            detector_id=self.detector.id,
        )

        event_data = WorkflowEventData(
            event=self.activity,
            group=self.group,
            organization=self.organization,
        )

        mock_evaluate.assert_called_once_with({self.workflow}, event_data, mock.ANY)
        assert mock_eval_actions.call_count == 0

        mock_logger.info.assert_called_once()
        (log_name,) = mock_logger.info.call_args.args
        assert log_name == "workflow_engine.process_workflows.evaluation"
        assert mock_logger.info.call_args.kwargs["extra"]["workflow_id"] == self.workflow.id
        assert (
            mock_logger.info.call_args.kwargs["extra"]["outcome"]
            == WorkflowEvaluationOutcome.NOT_TRIGGERED
        )

    @mock.patch(
        "sentry.workflow_engine.processors.action.get_eligible_actions",
        return_value=([], {}, set()),
    )
    def test_process_workflow_activity(self, mock_filter_actions: mock.MagicMock) -> None:
        self.workflow = self.create_workflow(organization=self.organization)

        self.action_group = self.create_data_condition_group(logic_type="any-short")
        self.action = self.create_action()
        self.create_data_condition_group_action(
            condition_group=self.action_group,
            action=self.action,
        )
        self.create_workflow_data_condition_group(self.workflow, self.action_group)

        self.create_detector_workflow(
            detector=self.detector,
            workflow=self.workflow,
        )

        expected_event_data = WorkflowEventData(
            event=self.activity,
            group=self.group,
            organization=self.organization,
        )

        process_workflow_activity(
            activity_id=self.activity.id,
            group_id=self.group.id,
            detector_id=self.detector.id,
        )

        mock_filter_actions.assert_called_once_with(
            {self.action_group}, expected_event_data, activity_detector=self.detector
        )

    def _create_workflow_with_action(self, **workflow_kwargs: Any) -> DataConditionGroup:
        workflow = self.create_workflow(organization=self.organization, **workflow_kwargs)
        action_group = self.create_data_condition_group(logic_type="any-short")
        self.create_data_condition_group_action(
            condition_group=action_group,
            action=self.create_action(),
        )
        self.create_workflow_data_condition_group(workflow, action_group)
        self.create_detector_workflow(detector=self.detector, workflow=workflow)
        return action_group

    @mock.patch(
        "sentry.workflow_engine.processors.action.get_eligible_actions",
        return_value=([], {}, set()),
    )
    def test_process_workflow_activity__matching_environment(
        self, mock_filter_actions: mock.MagicMock
    ) -> None:
        # An Activity has no environment of its own, so it is taken from the group.
        environment = self.create_environment(project=self.project)
        GroupEnvironment.objects.create(group_id=self.group.id, environment_id=environment.id)
        action_group = self._create_workflow_with_action(environment=environment)

        process_workflow_activity(
            activity_id=self.activity.id,
            group_id=self.group.id,
            detector_id=self.detector.id,
        )

        mock_filter_actions.assert_called_once_with(
            {action_group},
            WorkflowEventData(
                event=self.activity, group=self.group, organization=self.organization
            ),
            activity_detector=self.detector,
        )

    @mock.patch(
        "sentry.workflow_engine.processors.action.get_eligible_actions",
        return_value=([], {}, set()),
    )
    def test_process_workflow_activity__other_environment(
        self, mock_filter_actions: mock.MagicMock
    ) -> None:
        environment = self.create_environment(project=self.project)
        GroupEnvironment.objects.create(group_id=self.group.id, environment_id=environment.id)
        self._create_workflow_with_action(environment=self.create_environment(project=self.project))

        process_workflow_activity(
            activity_id=self.activity.id,
            group_id=self.group.id,
            detector_id=self.detector.id,
        )

        assert mock_filter_actions.call_count == 0

    @override_options({"workflow_engine.evaluation_log_sample_rate": 1.0})
    @mock.patch("sentry.workflow_engine.processors.workflow.evaluate_workflow_triggers")
    @mock.patch("sentry.workflow_engine.processors.evaluations.logging.logger")
    def test_process_workflow_activity__success_logs(
        self, mock_logger: mock.MagicMock, mock_evaluate_workflow_triggers: mock.MagicMock
    ) -> None:
        self.workflow = self.create_workflow(organization=self.organization)

        # Add additional data to ensure logs work as expected
        self.workflow.when_condition_group = self.create_data_condition_group()
        self.create_data_condition(condition_group=self.workflow.when_condition_group)
        self.workflow.save()

        self.action_group = self.create_data_condition_group(logic_type="any-short")
        self.action = self.create_action()
        self.create_data_condition_group_action(
            condition_group=self.action_group,
            action=self.action,
        )
        self.create_workflow_data_condition_group(self.workflow, self.action_group)

        self.create_detector_workflow(
            detector=self.detector,
            workflow=self.workflow,
        )

        trigger_eval = DataConditionGroupEvaluation(
            result=True,
            triggered=True,
            data={"condition_evaluations": [], "logic_type": "any"},
        )
        mock_evaluate_workflow_triggers.return_value = (
            {self.workflow: trigger_eval},
            {},
            EvaluationStats(),
            {self.workflow: trigger_eval},
        )
        process_workflow_activity(
            activity_id=self.activity.id,
            group_id=self.group.id,
            detector_id=self.detector.id,
        )

        mock_logger.info.assert_called_once()
        (log_name,) = mock_logger.info.call_args.args
        assert log_name == "workflow_engine.process_workflows.evaluation"
        artifact = mock_logger.info.call_args.kwargs["extra"]
        assert artifact["workflow_id"] == self.workflow.id
        assert artifact["triggered_action_ids"] == [self.action.id]
        assert artifact["outcome"] == WorkflowEvaluationOutcome.ACTIONS_TRIGGERED

    @mock.patch("sentry.workflow_engine.tasks.workflows.metrics.incr")
    def test__e2e__issue_plat_to_processed(self, mock_incr: mock.MagicMock) -> None:
        self.message = StatusChangeMessageData(
            id="test-id",
            fingerprint=["group-1"],
            project_id=self.project.id,
            new_status=GroupStatus.RESOLVED,
            new_substatus=None,
            detector_id=self.detector.id,
            activity_data={},
        )

        with self.tasks():
            update_status(self.group, self.message)

            # Workflow engine evaluated activity update in process_workflows
            mock_incr.assert_any_call(
                "workflow_engine.tasks.process_workflows.activity_update.executed",
                tags={
                    "activity_type": self.activity.type,
                    "detector_type": self.detector.type,
                },
                sample_rate=1.0,
            )

    @mock.patch("sentry.issues.status_change_consumer.get_group_from_fingerprint")
    @mock.patch("sentry.workflow_engine.tasks.workflows.metrics.incr")
    def test__e2e__issue_plat_to_processed_activity_data_is_set(
        self,
        mock_incr: mock.MagicMock,
        mock_get_group_from_fingerprint: mock.MagicMock,
    ) -> None:
        mock_get_group_from_fingerprint.return_value = self.group

        self.message = StatusChangeMessageData(
            id="test-id",
            fingerprint=["test-fingerprint"],
            project_id=self.project.id,
            new_status=GroupStatus.RESOLVED,
            new_substatus=None,
            detector_id=self.detector.id,
            activity_data={"test": "test"},
        )

        with (
            self.tasks(),
            traces.start_span(
                name="issues.status_change_consumer",
                attributes={"sentry.op": "process_status_change_message"},
            ) as span,
        ):
            process_status_change_message(self.message, span)

            # Workflow engine evaluated activity update in process_workflows
            mock_incr.assert_any_call(
                "workflow_engine.tasks.process_workflows.activity_update.executed",
                tags={
                    "activity_type": self.activity.type,
                    "detector_type": self.detector.type,
                },
                sample_rate=1.0,
            )

            # Check that the activity data is correctly stored in the database and the data is populated correctly
            with assume_test_silo_mode_of(Activity):
                latest_activity = (
                    Activity.objects.filter(group_id=self.group.id, type=self.activity.type)
                    .order_by("-datetime")
                    .first()
                )
                assert latest_activity is not None
                assert latest_activity.data == {
                    "test": "test",
                }
