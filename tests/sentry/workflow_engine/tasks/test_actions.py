import uuid
from functools import partial
from unittest.mock import Mock, patch

import pytest
from sentry_protos.taskbroker.v1.taskbroker_pb2 import RetryState, TaskActivation
from taskbroker_client.retry import RetryTaskError
from taskbroker_client.state import clear_current_task, set_current_task
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.eventstream.base import GroupState
from sentry.services.eventstore.models import GroupEvent
from sentry.shared_integrations.exceptions import ApiUnauthorized
from sentry.testutils.cases import TestCase
from sentry.types.activity import ActivityType
from sentry.workflow_engine.models import Action, Detector
from sentry.workflow_engine.tasks.actions import build_trigger_action_task_params, trigger_action
from sentry.workflow_engine.types import UnsupportedActionEvent, WorkflowEventData


class TestBuildTriggerActionTaskParams(TestCase):
    def setUp(self) -> None:
        self.project = self.create_project()
        self.group = self.create_group(project=self.project)

    def test_build_trigger_action_task_params_basic(self) -> None:
        mock_group_event = Mock(spec=GroupEvent)
        mock_group_event.event_id = "event-123"
        mock_group_event.occurrence_id = "occurrence-456"
        mock_group_event.group_id = self.group.id

        event_data = WorkflowEventData(event=mock_group_event, group=self.group)
        action = Action(id=1, type=Action.Type.SLACK)

        params = build_trigger_action_task_params(action, event_data, {}, workflow_id=42)

        assert params["action_id"] == 1
        assert params["workflow_id"] == 42
        assert params["event_id"] == "event-123"
        assert params["occurrence_id"] == "occurrence-456"
        assert params["group_id"] == self.group.id
        assert "notification_uuid" not in params

    def test_build_trigger_action_task_params_with_workflow_uuid_map(self) -> None:
        mock_group_event = Mock(spec=GroupEvent)
        mock_group_event.event_id = "event-123"
        mock_group_event.occurrence_id = "occurrence-456"
        mock_group_event.group_id = self.group.id

        event_data = WorkflowEventData(event=mock_group_event, group=self.group)
        action = Action(id=1, type=Action.Type.SLACK)

        expected_notification_uuid = str(uuid.uuid4())
        workflow_uuid_map = {42: expected_notification_uuid}

        params = build_trigger_action_task_params(
            action, event_data, workflow_uuid_map, workflow_id=42
        )

        assert params["action_id"] == 1
        assert params["workflow_id"] == 42
        assert params["notification_uuid"] == expected_notification_uuid

    def test_build_trigger_action_task_params_workflow_not_in_map(self) -> None:
        mock_group_event = Mock(spec=GroupEvent)
        mock_group_event.event_id = "event-123"
        mock_group_event.occurrence_id = "occurrence-456"
        mock_group_event.group_id = self.group.id

        event_data = WorkflowEventData(event=mock_group_event, group=self.group)
        action = Action(id=1, type=Action.Type.SLACK)

        workflow_uuid_map = {99: str(uuid.uuid4())}

        params = build_trigger_action_task_params(
            action, event_data, workflow_uuid_map, workflow_id=42
        )

        assert params["action_id"] == 1
        assert params["workflow_id"] == 42
        assert "notification_uuid" not in params


# The broker stores `times + 1` as max_attempts once the worker schedules a retry, so later
# attempts see max_attempts=4 for Retry(times=3).
FIRST_ATTEMPT = RetryState(attempts=0, max_attempts=3)
SECOND_ATTEMPT = RetryState(attempts=1, max_attempts=4)
FINAL_ATTEMPT = RetryState(attempts=2, max_attempts=4)


class TestTriggerAction(TestCase):
    def test_selected_detector_reaches_handler_only_in_own_organization(self) -> None:
        activity = self.create_group_activity(group=self.group, type=ActivityType.NOTE.value)
        action = self.create_action()
        detector = self.create_detector(project=self.project)
        foreign_detector = self.create_detector(
            project=self.create_project(organization=self.create_organization())
        )
        state = GroupState(
            id=self.group.id, is_new=False, is_regression=False, is_new_group_environment=False
        )
        trigger = partial(
            trigger_action,
            action_id=action.id,
            workflow_id=self.create_workflow().id,
            event_id=None,
            activity_id=activity.id,
            group_id=self.group.id,
            occurrence_id=None,
            group_state=state,
            has_escalated=False,
        )
        with (
            patch.object(Action, "get_handler") as handler,
            patch("sentry.workflow_engine.processors.detector.get_preferred_detector") as lookup,
        ):
            trigger(detector_id=detector.id)
            invocation = handler.return_value.execute.call_args.args[0]
            assert invocation.detector == detector
            handler.return_value.execute.reset_mock()
            trigger(detector_id=foreign_detector.id)
            handler.return_value.execute.assert_not_called()
            lookup.assert_not_called()

    def call_trigger_action(
        self, action: Mock, retry_state: RetryState, *, detector_error: Exception | None = None
    ) -> None:
        event_data = Mock()
        detector = Mock(type="error")
        set_current_task(TaskActivation(retry_state=retry_state))
        self.addCleanup(clear_current_task)

        with (
            patch("sentry.workflow_engine.tasks.actions.Action.objects.get", return_value=action),
            patch(
                "sentry.workflow_engine.tasks.actions.build_workflow_event_data_from_event",
                return_value=event_data,
            ),
            patch(
                "sentry.workflow_engine.processors.detector.get_preferred_detector",
                return_value=detector,
                side_effect=detector_error,
            ),
        ):
            trigger_action(
                action_id=action.id,
                workflow_id=1,
                event_id="event-id",
                activity_id=None,
                group_id=1,
                occurrence_id=None,
                group_state=GroupState(
                    id=1,
                    is_new=True,
                    is_regression=False,
                    is_new_group_environment=False,
                ),
                has_escalated=False,
            )

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_missing_preferred_detector_follows_retry_policy(self, capture: Mock) -> None:
        action = Mock(id=1, type=Action.Type.SLACK)
        error = Detector.DoesNotExist()
        with pytest.raises(RetryTaskError):
            self.call_trigger_action(action, FIRST_ATTEMPT, detector_error=error)
        capture.assert_not_called()

        self.call_trigger_action(action, FINAL_ATTEMPT, detector_error=error)
        capture.assert_called_once_with(error)
        action.trigger.assert_not_called()

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_reports_and_suppresses_trigger_exception_on_final_attempt(
        self, mock_capture_exception: Mock
    ) -> None:
        error = RuntimeError("action failed")
        action = Mock(id=1, type=Action.Type.SLACK)
        action.trigger.side_effect = error

        self.call_trigger_action(action, retry_state=FINAL_ATTEMPT)

        mock_capture_exception.assert_called_once_with(error)

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_reports_and_suppresses_processing_deadline_on_final_attempt(
        self, mock_capture_exception: Mock
    ) -> None:
        error = ProcessingDeadlineExceeded("action timed out")
        action = Mock(id=1, type=Action.Type.SLACK)
        action.trigger.side_effect = error

        self.call_trigger_action(action, retry_state=FINAL_ATTEMPT)

        mock_capture_exception.assert_called_once_with(error)

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_reports_wrapped_cause_on_final_attempt(self, mock_capture_exception: Mock) -> None:
        cause = ApiUnauthorized("Could not authenticate")
        wrapped = RetryTaskError()
        wrapped.__cause__ = cause
        action = Mock(id=1, type=Action.Type.OPSGENIE)
        action.trigger.side_effect = wrapped

        self.call_trigger_action(action, retry_state=FINAL_ATTEMPT)

        mock_capture_exception.assert_called_once_with(cause)

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_suppresses_ignored_trigger_exception(self, mock_capture_exception: Mock) -> None:
        action = Mock(id=1, type=Action.Type.SLACK)
        action.trigger.side_effect = Action.DoesNotExist()

        self.call_trigger_action(action, retry_state=FIRST_ATTEMPT)

        mock_capture_exception.assert_not_called()

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_raises_trigger_exception_when_retries_remain(
        self, mock_capture_exception: Mock
    ) -> None:
        error = RuntimeError("action failed")
        action = Mock(id=1, type=Action.Type.SLACK)
        action.trigger.side_effect = error

        with pytest.raises(RetryTaskError):
            self.call_trigger_action(action, retry_state=FIRST_ATTEMPT)

        mock_capture_exception.assert_not_called()

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_raises_processing_deadline_when_retries_remain(
        self, mock_capture_exception: Mock
    ) -> None:
        action = Mock(id=1, type=Action.Type.SLACK)
        action.trigger.side_effect = ProcessingDeadlineExceeded("action timed out")

        with pytest.raises(RetryTaskError):
            self.call_trigger_action(action, retry_state=FIRST_ATTEMPT)

        mock_capture_exception.assert_not_called()

    @patch("sentry.workflow_engine.tasks.actions.sentry_sdk.capture_exception")
    def test_raises_trigger_exception_on_retried_attempt_with_retries_remaining(
        self, mock_capture_exception: Mock
    ) -> None:
        action = Mock(id=1, type=Action.Type.SLACK)
        action.trigger.side_effect = RuntimeError("action failed")

        with pytest.raises(RetryTaskError):
            self.call_trigger_action(action, retry_state=SECOND_ATTEMPT)

        mock_capture_exception.assert_not_called()

    def test_unsupported_event_is_not_retried(self) -> None:
        action = Mock(id=1, type=Action.Type.SLACK)
        action.trigger.side_effect = UnsupportedActionEvent("This action requires an issue group")
        self.call_trigger_action(action, retry_state=FIRST_ATTEMPT)
        action.trigger.assert_called_once()
