from datetime import timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.db import connection
from django.utils import timezone

from sentry.constants import ObjectStatus
from sentry.integrations.base import IntegrationFeatures
from sentry.models.activity import Activity
from sentry.notifications.models.notificationaction import ActionTarget
from sentry.testutils.helpers.datetime import freeze_time
from sentry.types.activity import ActivityType
from sentry.workflow_engine.buffer.batch_client import DelayedWorkflowClient
from sentry.workflow_engine.models import (
    Action,
    DataConditionGroup,
    Workflow,
    WorkflowActionGroupStatus,
    WorkflowFireHistory,
)
from sentry.workflow_engine.processors.action import (
    StatusUpdateResult,
    _get_eligible_action_workflows,
    fire_actions,
    get_eligible_actions,
    get_workflow_action_group_statuses,
    is_action_permitted,
    process_workflow_action_group_statuses,
    trigger_actions,
    update_workflow_action_group_statuses,
)
from sentry.workflow_engine.processors.workflow import process_workflows
from sentry.workflow_engine.registry import action_handler_registry
from sentry.workflow_engine.types import (
    ActionHandler,
    FeatureGate,
    UnsupportedActionEvent,
    WorkflowEventData,
    WorkflowType,
)
from tests.sentry.workflow_engine.test_base import BaseWorkflowTest, OrganizationEvent


@freeze_time("2024-01-09")
class TestGetEligibleActions(BaseWorkflowTest):
    def setUp(self) -> None:
        (
            self.workflow,
            self.detector,
            self.detector_workflow,
            self.workflow_triggers,
        ) = self.create_detector_and_workflow(config={"frequency": 30})

        self.action_group, self.action = self.create_workflow_action(workflow=self.workflow)

        self.group, self.event, self.group_event = self.create_group_event(
            occurrence=self.build_occurrence(evidence_data={"detector_id": self.detector.id})
        )
        self.event_data = WorkflowEventData(event=self.group_event, group=self.group)

    def test_unsupported_event_does_not_consume_frequency(self) -> None:
        shared_group, _ = self.create_workflow_action(self.workflow, action=self.action)
        action_groups = {self.action_group, shared_group}
        with patch.object(
            self.action.get_handler(),
            "validate_event_data",
            side_effect=UnsupportedActionEvent("Unsupported event"),
        ) as validate:
            eligible = _get_eligible_action_workflows(action_groups, self.event_data)
        validate.assert_called_once_with(self.event_data)
        assert eligible == {}
        assert not WorkflowActionGroupStatus.objects.exists()

        eligible = _get_eligible_action_workflows({self.action_group}, self.event_data)
        assert eligible == {self.action: {self.workflow.id}}

    def test_excludes_actions_being_deleted_before_frequency(self) -> None:
        other_group, other_action = self.create_workflow_action(self.workflow)
        self.action.update(status=ObjectStatus.PENDING_DELETION)
        other_action.update(status=ObjectStatus.DELETION_IN_PROGRESS)

        with self.assertNumQueries(1):
            eligible = _get_eligible_action_workflows(
                {self.action_group, other_group}, self.event_data
            )

        assert eligible == {}
        assert not WorkflowActionGroupStatus.objects.exists()

    def test(self) -> None:
        status_1 = WorkflowActionGroupStatus.objects.create(
            workflow=self.workflow, action=self.action, group=self.group
        )
        status_1.update(date_updated=timezone.now() - timedelta(days=1))

        _, action = self.create_workflow_action(workflow=self.workflow)
        status_2 = WorkflowActionGroupStatus.objects.create(
            workflow=self.workflow, action=action, group=self.group
        )

        triggered_actions, action_to_workflow_id, _ = get_eligible_actions(
            set(DataConditionGroup.objects.all()), self.event_data
        )
        assert set(triggered_actions) == {self.action}
        assert set(action_to_workflow_id.values()) == {self.workflow.id}

        for status in [status_1, status_2]:
            status.refresh_from_db()
            assert status.date_updated == timezone.now()

    def test_multiple_workflows(self) -> None:
        status_1 = WorkflowActionGroupStatus.objects.create(
            workflow=self.workflow, action=self.action, group=self.group
        )
        status_1.update(date_updated=timezone.now() - timedelta(hours=1))

        workflow = self.create_workflow(organization=self.organization, config={"frequency": 1440})
        self.create_detector_workflow(detector=self.detector, workflow=workflow)
        _, action_2 = self.create_workflow_action(workflow=workflow)
        status_2 = WorkflowActionGroupStatus.objects.create(
            workflow=workflow, action=action_2, group=self.group
        )

        action_3 = self.create_action(type=Action.Type.PLUGIN)
        self.create_workflow_action(workflow=workflow, action=action_3)

        status_3 = WorkflowActionGroupStatus.objects.create(
            workflow=workflow, action=action_3, group=self.group
        )
        status_3.update(date_updated=timezone.now() - timedelta(days=2))

        triggered_actions, action_to_workflow_id, _ = get_eligible_actions(
            set(DataConditionGroup.objects.all()), self.event_data
        )
        assert set(triggered_actions) == {self.action, action_3}

        for status in [status_1, status_2, status_3]:
            status.refresh_from_db()
            assert status.date_updated == timezone.now()

    def test_multiple_workflows_single_action__first_fire(self) -> None:
        workflow = self.create_workflow(organization=self.organization, config={"frequency": 1440})
        action_group = self.create_data_condition_group(logic_type="any-short")
        self.create_data_condition_group_action(
            condition_group=action_group,
            action=self.action,
        )  # shared action
        self.create_workflow_data_condition_group(workflow, action_group)

        with patch(
            "sentry.workflow_engine.processors.action.trigger_action.apply_async"
        ) as enqueue:
            triggered = trigger_actions(
                {self.action_group, action_group},
                self.event_data,
                is_delayed=False,
                start_timestamp=timezone.now(),
            )
        histories = {
            history.workflow_id: history.notification_uuid for history in triggered.histories
        }
        assert histories.keys() == {self.workflow.id, workflow.id}
        enqueue.assert_called_once()
        params = enqueue.call_args.kwargs["kwargs"]
        assert params["action_id"] == self.action.id
        assert params["workflow_id"] == self.workflow.id
        assert params["notification_uuid"] == str(histories[self.workflow.id])
        assert WorkflowActionGroupStatus.objects.filter(action=self.action).count() == 2

    def test_multiple_workflows_single_action__later_fire(self) -> None:
        workflow = self.create_workflow(organization=self.organization, config={"frequency": 1440})
        action_group = self.create_data_condition_group(logic_type="any-short")
        self.create_data_condition_group_action(
            condition_group=action_group,
            action=self.action,
        )  # shared action
        self.create_workflow_data_condition_group(workflow, action_group)

        status = WorkflowActionGroupStatus.objects.create(
            workflow=workflow, action=self.action, group=self.group
        )
        status.update(date_updated=timezone.now() - timedelta(hours=1))

        triggered_actions, action_to_workflow_id, eligible_workflow_ids = get_eligible_actions(
            set(DataConditionGroup.objects.all()), self.event_data
        )
        assert eligible_workflow_ids == {self.workflow.id}
        # fires one action for the workflow that can fire it
        assert set(triggered_actions) == {self.action}
        assert set(action_to_workflow_id.values()) == {self.workflow.id}

        assert WorkflowActionGroupStatus.objects.filter(action=self.action).count() == 2

        assert (
            WorkflowActionGroupStatus.objects.get(
                workflow=self.workflow, action=self.action, group=self.group
            ).date_updated
            == timezone.now()
        )

        status.refresh_from_db()
        assert status.date_updated == timezone.now() - timedelta(hours=1)

    def test_get_workflow_action_group_statuses(self) -> None:
        workflow = self.create_workflow(organization=self.organization)
        WorkflowActionGroupStatus.objects.create(
            workflow=workflow, action=self.action, group=self.group
        )
        status = WorkflowActionGroupStatus.objects.create(
            workflow=self.workflow, action=self.action, group=self.group
        )
        workflow_ids = {self.workflow.id, workflow.id}

        action_to_statuses = get_workflow_action_group_statuses(
            {self.action.id: {self.workflow.id}}, self.group, workflow_ids
        )
        assert action_to_statuses == {self.action.id: [status]}

    def test_process_workflow_action_group_statuses(self) -> None:
        workflow = self.create_workflow(organization=self.organization, config={"frequency": 1440})
        action_group = self.create_data_condition_group(logic_type="any-short")
        self.create_data_condition_group_action(
            condition_group=action_group,
            action=self.action,
        )  # shared action
        self.create_workflow_data_condition_group(workflow, action_group)
        status = WorkflowActionGroupStatus.objects.create(
            workflow=workflow, action=self.action, group=self.group
        )
        status.update(date_updated=timezone.now() - timedelta(hours=1))

        _, action = self.create_workflow_action(workflow=workflow)
        status_2 = WorkflowActionGroupStatus.objects.create(
            workflow=workflow, action=action, group=self.group
        )
        status_2.update(date_updated=timezone.now() - timedelta(days=1, minutes=1))

        frequencies = {workflow.id: timedelta(days=1), self.workflow.id: timedelta(minutes=30)}
        action_to_statuses = {self.action.id: [status], action.id: [status_2]}
        action_to_workflows_ids = {self.action.id: {self.workflow.id}, action.id: {workflow.id}}

        action_to_workflow_ids, statuses_to_update, missing_statuses = (
            process_workflow_action_group_statuses(
                action_to_workflows_ids, action_to_statuses, frequencies, self.group, timezone.now()
            )
        )

        assert action_to_workflow_ids == {
            self.action.id: {self.workflow.id},
            action.id: {workflow.id},
        }
        assert statuses_to_update == {status_2.id}

        assert len(missing_statuses) == 1

        missing_status = missing_statuses[0]
        assert missing_status.workflow == self.workflow
        assert missing_status.action == self.action
        assert missing_status.group == self.group

    def test_update_workflow_action_group_statuses(self) -> None:
        status = WorkflowActionGroupStatus.objects.create(
            workflow=self.workflow, action=self.action, group=self.group
        )
        status.update(date_updated=timezone.now() - timedelta(hours=1))

        _, action = self.create_workflow_action(workflow=self.workflow)
        statuses_to_create = [
            WorkflowActionGroupStatus(
                workflow=self.workflow, action=action, group=self.group, date_updated=timezone.now()
            )
        ]
        update_workflow_action_group_statuses(timezone.now(), {status.id}, statuses_to_create)

        all_statuses = WorkflowActionGroupStatus.objects.all()
        assert all_statuses.count() == 2
        for status in all_statuses:
            assert status.date_updated == timezone.now()

    def test_returns_uncreated_statuses(self) -> None:
        WorkflowActionGroupStatus.objects.create(
            workflow=self.workflow, action=self.action, group=self.group
        )

        statuses_to_create = [
            WorkflowActionGroupStatus(
                workflow=self.workflow,
                action=self.action,
                group=self.group,
                date_updated=timezone.now(),
            )
        ]
        result = update_workflow_action_group_statuses(timezone.now(), set(), statuses_to_create)

        assert result.not_created == [(self.workflow.id, self.action.id)]

    def test_update_workflow_action_group_statuses_missing_group(self) -> None:
        new_group = self.create_group()
        new_group2 = self.create_group()
        _, new_action = self.create_workflow_action(workflow=self.workflow)

        to_create = [
            WorkflowActionGroupStatus(
                workflow=self.workflow,
                action=self.action,
                group_id=new_group.id,
                date_updated=timezone.now(),
            ),
            WorkflowActionGroupStatus(
                workflow=self.workflow,
                action=new_action,
                group_id=new_group2.id,
                date_updated=timezone.now(),
            ),
        ]

        new_group.delete()

        # The FK constraint on group_id is DEFERRABLE INITIALLY DEFERRED,
        # so within the test transaction the delete above doesn't enforce the
        # FK check. Set constraints to immediate so the INSERT behaves like
        # production (separate transactions).
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

        result = update_workflow_action_group_statuses(timezone.now(), set(), to_create)
        assert result.created == 1
        assert result.not_created == [(self.workflow.id, self.action.id)]

    @patch("sentry.workflow_engine.processors.action.update_workflow_action_group_statuses")
    def test_does_not_fire_for_uncreated_statuses(self, mock_update: MagicMock) -> None:
        mock_update.return_value = StatusUpdateResult(
            updated=0, created=0, not_created=[(self.workflow.id, self.action.id)]
        )

        triggered_actions, action_to_workflow_id, _ = get_eligible_actions(
            set(DataConditionGroup.objects.all()), self.event_data
        )

        assert set(triggered_actions) == set()

    @patch("sentry.workflow_engine.processors.action.update_workflow_action_group_statuses")
    def test_fires_for_non_conflicting_workflow(self, mock_update: MagicMock) -> None:
        workflow = self.create_workflow(organization=self.organization, config={"frequency": 1440})
        action_group = self.create_data_condition_group(logic_type="any-short")
        self.create_data_condition_group_action(
            condition_group=action_group,
            action=self.action,
        )  # shared action
        self.create_workflow_data_condition_group(workflow, action_group)

        mock_update.return_value = StatusUpdateResult(
            updated=0, created=0, not_created=[(self.workflow.id, self.action.id)]
        )

        triggered_actions, action_to_workflow_id, _ = get_eligible_actions(
            set(DataConditionGroup.objects.all()), self.event_data
        )

        assert set(triggered_actions) == {self.action}
        assert action_to_workflow_id[self.action.id] == workflow.id

    def test_skips_action_with_no_workflow(self) -> None:
        orphan_group = self.create_data_condition_group(logic_type="any-short")
        orphan_action = self.create_action(type=Action.Type.PLUGIN)
        self.create_data_condition_group_action(
            condition_group=orphan_group,
            action=orphan_action,
        )
        # No WorkflowDataConditionGroup links orphan_group to any workflow

        triggered_actions, action_to_workflow_id, _ = get_eligible_actions(
            {self.action_group, orphan_group}, self.event_data
        )

        # The orphan action should not appear; the normal action still fires
        assert set(triggered_actions) == {self.action}


class TestIsActionPermitted(BaseWorkflowTest):
    def test_non_integration_action_requires_handler_features(self) -> None:
        class GatedActionHandler(ActionHandler):
            required_features = (FeatureGate("organizations:seer-automations"),)

        with patch(
            "sentry.workflow_engine.processors.action.action_handler_registry.get",
            return_value=GatedActionHandler,
        ):
            with self.feature({"organizations:seer-automations": False}):
                assert not is_action_permitted(Action.Type.SEER_INVESTIGATION, self.organization)

            with self.feature("organizations:seer-automations"):
                assert is_action_permitted(Action.Type.SEER_INVESTIGATION, self.organization)

    def test_integration_requires_handler_and_provider_features(self) -> None:
        class GatedActionHandler(ActionHandler):
            required_features = (FeatureGate("organizations:seer-automations"),)

        with (
            patch(
                "sentry.workflow_engine.processors.action.action_handler_registry.get",
                return_value=GatedActionHandler,
            ),
            patch(
                "sentry.workflow_engine.processors.action._get_integration_features",
                return_value=frozenset({IntegrationFeatures.ALERT_RULE}),
            ),
        ):
            with self.feature(
                {
                    "organizations:seer-automations": False,
                    "organizations:integrations-alert-rule": True,
                }
            ):
                assert not is_action_permitted(Action.Type.SLACK, self.organization)

            with self.feature(
                {
                    "organizations:seer-automations": True,
                    "organizations:integrations-alert-rule": False,
                }
            ):
                assert not is_action_permitted(Action.Type.SLACK, self.organization)

            with self.feature(
                {
                    "organizations:seer-automations": True,
                    "organizations:integrations-alert-rule": True,
                }
            ):
                assert is_action_permitted(Action.Type.SLACK, self.organization)

    @patch("sentry.workflow_engine.processors.action._get_integration_features")
    def test_basic(self, mock_get_features: MagicMock) -> None:
        org = self.create_organization()

        # Test non-integration actions (should always be permitted)
        assert is_action_permitted(Action.Type.EMAIL, org)
        assert is_action_permitted(Action.Type.SENTRY_APP, org)

        # Single rule.
        mock_get_features.return_value = {IntegrationFeatures.ALERT_RULE}
        with self.feature({"organizations:integrations-alert-rule": False}):
            assert not is_action_permitted(Action.Type.SLACK, org)

        with self.feature("organizations:integrations-alert-rule"):
            assert is_action_permitted(Action.Type.SLACK, org)

        # Multiple required features.
        mock_get_features.return_value = {
            IntegrationFeatures.ALERT_RULE,
            IntegrationFeatures.ISSUE_BASIC,
        }
        with self.feature(
            {
                "organizations:integrations-alert-rule": True,
                "organizations:integrations-issue-basic": False,
            }
        ):
            assert not is_action_permitted(Action.Type.JIRA, org)

        # Both need to be enabled for permission.
        with self.feature(
            {
                "organizations:integrations-alert-rule": True,
                "organizations:integrations-issue-basic": True,
            }
        ):
            assert is_action_permitted(Action.Type.JIRA, org)


@freeze_time("2024-01-09")
class TestActionFrequencyEligibility(BaseWorkflowTest):
    def setUp(self) -> None:
        self.unthrottled = self.create_workflow(config={"frequency": 0})
        self.unthrottled_group, self.action = self.create_workflow_action(
            self.unthrottled,
            action=self.create_action(
                type=Action.Type.EMAIL,
                config={"target_type": ActionTarget.USER, "target_identifier": str(self.user.id)},
            ),
        )
        self.throttled = self.create_workflow(config={"frequency": 30})
        self.throttled_group, self.throttled_action = self.create_workflow_action(self.throttled)
        self.activity = Activity(
            project=self.project,
            group=self.group,
            type=ActivityType.ASSIGNED.value,
            data={"assignee": str(self.user.id)},
        )
        self.activity.save()
        self.event_data = WorkflowEventData(event=self.activity, group=self.group)

    def test_group_less_event_skips_frequency_and_rejects_unsupported_actions(self) -> None:
        supported_group, _ = self.create_workflow_action(self.throttled, action=self.action)
        event_data = WorkflowEventData(
            event=OrganizationEvent(organization_id=self.organization.id, event_id=uuid4()),
            organization=self.organization,
        )
        with (
            patch.dict(action_handler_registry.registrations, {Action.Type.EMAIL: ActionHandler}),
            self.assertNumQueries(1),
        ):
            actions, action_to_workflow_id, _ = get_eligible_actions(
                {supported_group, self.throttled_group}, event_data
            )
            assert actions == [self.action]
        assert action_to_workflow_id == {self.action.id: self.throttled.id}
        assert not WorkflowActionGroupStatus.objects.exists()

    def test_unset_frequency_bypasses_status(self) -> None:
        for config in ({}, {"frequency": None}):
            Workflow.objects.filter(pk=self.throttled.pk).update(config=config)
            assert _get_eligible_action_workflows({self.throttled_group}, self.event_data) == {
                self.throttled_action: {self.throttled.id}
            }
        assert not WorkflowActionGroupStatus.objects.exists()

    def test_unthrottled_dispatch_reuses_loaded_actions(self) -> None:
        shared_group, _ = self.create_workflow_action(self.unthrottled, action=self.action)
        groups = {self.unthrottled_group, shared_group}
        with (
            patch("sentry.workflow_engine.processors.action.trigger_action.apply_async") as enqueue,
            self.assertNumQueries(1),
        ):
            actions, attribution, eligible_workflow_ids = get_eligible_actions(
                groups, self.event_data
            )
            fire_actions(actions, self.event_data, {}, attribution)
        assert actions == [self.action]
        assert eligible_workflow_ids == {self.unthrottled.id}
        enqueue.assert_called_once()

    def test_shared_action_keeps_only_eligible_workflows(self) -> None:
        shared_group, _ = self.create_workflow_action(self.throttled, action=self.action)
        groups = {self.unthrottled_group, shared_group}
        assert _get_eligible_action_workflows(groups, self.event_data) == {
            self.action: {self.unthrottled.id, self.throttled.id}
        }
        assert _get_eligible_action_workflows(groups, self.event_data) == {
            self.action: {self.unthrottled.id}
        }

    def test_insert_conflict_does_not_drop_unthrottled_workflow(self) -> None:
        shared_group, _ = self.create_workflow_action(self.throttled, action=self.action)
        with patch(
            "sentry.workflow_engine.processors.action.update_workflow_action_group_statuses",
            return_value=StatusUpdateResult(
                updated=0,
                created=0,
                not_created=[(self.throttled.id, self.action.id)],
            ),
        ):
            eligible = _get_eligible_action_workflows(
                {self.unthrottled_group, shared_group}, self.event_data
            )
        assert eligible == {self.action: {self.unthrottled.id}}

    def test_equivalent_unthrottled_actions_dispatch_once_per_evaluation(self) -> None:
        duplicate = self.create_action(type=Action.Type.EMAIL, config=self.action.config)
        self.create_workflow_action(self.unthrottled, action=duplicate)
        detector = self.create_detector(project=self.project)
        with (
            patch(
                "sentry.workflow_engine.processors.workflow.get_workflows_by_detectors",
                return_value={self.unthrottled},
            ),
            patch("sentry.workflow_engine.processors.action.trigger_action.apply_async") as enqueue,
        ):
            for expected_calls in (1, 2):
                process_workflows(
                    DelayedWorkflowClient(), self.event_data, timezone.now(), detector=detector
                )
                assert enqueue.call_count == expected_calls
        assert not WorkflowActionGroupStatus.objects.exists()

    def test_excludes_other_organizations(self) -> None:
        foreign = self.create_workflow(organization=self.create_organization())
        foreign_group, _ = self.create_workflow_action(foreign)
        eligible = _get_eligible_action_workflows({foreign_group}, self.event_data)
        assert eligible == {}
        assert not WorkflowActionGroupStatus.objects.exists()

    def test_projectless_activity_only_records_supported_actions(self) -> None:
        self.throttled.update(type=WorkflowType.INBOX)
        inbox = self.create_workflow(type=WorkflowType.INBOX, config={"frequency": 0})
        _, action = self.create_workflow_action(
            inbox, action=self.create_action(type=Action.Type.ADD_TO_INBOX, config={}, data={})
        )
        detector = self.create_all_projects_detector(self.organization)
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.ASSIGNED.value,
            data={"assignee": str(self.user.id), "assigneeType": "user"},
        )
        with (
            self.feature("organizations:workflow-engine-activity-workflows"),
            patch("sentry.workflow_engine.processors.action.trigger_action.apply_async") as enqueue,
        ):
            process_workflows(
                DelayedWorkflowClient(),
                WorkflowEventData(event=activity, group=self.group),
                timezone.now(),
                detector=detector,
            )
        assert not WorkflowActionGroupStatus.objects.exists()
        assert WorkflowFireHistory.objects.get().workflow_id == inbox.id
        enqueue.assert_called_once()
        params = enqueue.call_args.kwargs["kwargs"]
        assert params["action_id"] == action.id
        assert params["detector_id"] == detector.id

    def test_mixed_activity_processing_preserves_throttle_and_notification_uuid(self) -> None:
        self.unthrottled.update(type=WorkflowType.INBOX)
        # Prime only the alert's throttle, then evaluate both workflows normally.
        get_eligible_actions({self.throttled_group}, self.event_data)
        status = WorkflowActionGroupStatus.objects.get()
        status.update(date_updated=timezone.now() - timedelta(minutes=1))
        previous_date = status.date_updated
        detector = self.create_detector(project=self.project)
        with (
            patch(
                "sentry.workflow_engine.processors.workflow.get_workflows_by_detectors",
                return_value={self.unthrottled, self.throttled},
            ),
            patch("sentry.workflow_engine.processors.action.trigger_action.apply_async") as enqueue,
        ):
            result = process_workflows(
                DelayedWorkflowClient(), self.event_data, timezone.now(), detector=detector
            )
        assert result.has_triggered_actions()
        enqueue.assert_called_once()
        params = enqueue.call_args.kwargs["kwargs"]
        assert params["action_id"] == self.action.id
        assert params["workflow_id"] == self.unthrottled.id
        assert params["activity_id"] == self.activity.id
        history = WorkflowFireHistory.objects.get()
        assert history.workflow_id == self.unthrottled.id
        assert params["notification_uuid"] == str(history.notification_uuid)
        status.refresh_from_db()
        assert status.date_updated == previous_date
        assert WorkflowActionGroupStatus.objects.count() == 1

    def test_inactive_action_records_frequency_and_history_without_dispatch(self) -> None:
        Action.objects.filter(pk=self.throttled_action.pk).update(
            status=ObjectStatus.DISABLED, type="seer_workflow"
        )
        detector = self.create_detector(project=self.project)
        with (
            patch(
                "sentry.workflow_engine.processors.workflow.get_workflows_by_detectors",
                return_value={self.throttled},
            ),
            patch("sentry.workflow_engine.processors.action.trigger_action.apply_async") as enqueue,
        ):
            process_workflows(
                DelayedWorkflowClient(), self.event_data, timezone.now(), detector=detector
            )
        assert WorkflowActionGroupStatus.objects.get().action_id == self.throttled_action.id
        assert WorkflowFireHistory.objects.get().workflow_id == self.throttled.id
        enqueue.assert_not_called()
