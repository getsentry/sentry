from datetime import timedelta
from typing import Any, cast
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
import responses
from django.utils import timezone

from sentry.eventstream.types import EventStreamEventType
from sentry.grouping.grouptype import ErrorGroupType
from sentry.incidents.endpoints.serializers.incident import IncidentSerializerResponse
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.models.alert_rule import AlertRuleDetectionType, AlertRuleThresholdType
from sentry.incidents.models.incident import IncidentStatus
from sentry.incidents.typings.metric_detector import (
    AlertContext,
    MetricIssueContext,
    NotificationContext,
)
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.options.project_option import ProjectOption
from sentry.rules.actions.notify_event_service import (
    NotifyEventServiceAction,
    send_incident_alert_notification,
)
from sentry.sentry_apps.tasks.sentry_apps import notify_sentry_app
from sentry.silo.base import SiloMode
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQuery
from sentry.snuba.subscriptions import create_snuba_query
from sentry.tasks.post_process import post_process_group
from sentry.testutils.cases import RuleTestCase, TestCase
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba
from sentry.utils import json
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType
from tests.sentry.workflow_engine.test_base import BaseWorkflowTest

pytestmark = [requires_snuba]


class NotifyEventServiceWebhookActionTest(RuleTestCase, BaseWorkflowTest):
    rule_cls = NotifyEventServiceAction

    def setUp(self) -> None:
        self.event = self.get_event()
        ProjectOption.objects.set_value(
            project=self.event.project, key="webhooks:urls", value="http://my-fake-webhook.io"
        )
        ProjectOption.objects.set_value(
            project=self.event.project, key="webhooks:enabled", value=True
        )

    @responses.activate
    def test_applies_correctly_for_legacy_webhooks_aci(self) -> None:
        responses.add(responses.POST, "http://my-fake-webhook.io")

        (
            error_workflow,
            error_detector,
            detector_workflow_error,
            condition_group,
        ) = self.create_detector_and_workflow(
            name_prefix="error",
            workflow_triggers=self.create_data_condition_group(),
            detector_type=ErrorGroupType.slug,
        )
        self.create_workflow_data_condition_group(
            workflow=error_workflow, condition_group=condition_group
        )
        # create webhook action
        action = self.create_action(
            config={
                "target_type": None,
                "target_display": None,
                "target_identifier": "webhooks",
            },
            type="webhook",
            data={},
        )
        self.create_data_condition_group_action(condition_group=condition_group, action=action)

        # create issue stream detector
        self.create_detector(
            project=self.project,
            type=IssueStreamGroupType.slug,
        )

        with self.tasks():
            post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=False,
                group_id=self.event.group_id,
                event_id=self.event.event_id,
                project_id=self.event.project.id,
                eventstream_type=EventStreamEventType.Error.value,
            )

        assert len(responses.calls) == 1

        payload = json.loads(responses.calls[0].request.body)
        assert payload["level"] == "error"
        assert payload["message"] == "こんにちは"
        assert payload["event"]["id"] == self.event.event_id
        assert payload["event"]["event_id"] == self.event.event_id
        assert payload["triggering_rules"] == ["error_workflow"]


class NotifyEventServiceSentryAppActionTest(RuleTestCase, BaseWorkflowTest):
    rule_cls = NotifyEventServiceAction

    def get_rule(self, **kwargs: Any) -> NotifyEventServiceAction:
        return cast(NotifyEventServiceAction, super().get_rule(**kwargs))

    def test_applies_correctly_for_sentry_apps(self) -> None:
        event = self.get_group_event()

        self.create_sentry_app(
            organization=event.organization, name="Test Application", is_alertable=True
        )

        rule = self.get_rule(data={"service": "test-application"})

        results = list(rule.after(event=event))

        assert len(results) == 1
        assert results[0].callback is notify_sentry_app

    def test_sentry_app_installed(self) -> None:
        event = self.get_event()

        self.create_sentry_app(
            organization=event.organization, name="Test Application", is_alertable=True
        )

        self.install = self.create_sentry_app_installation(
            slug="test-application", organization=event.organization
        )

        rule = self.get_rule(data={"service": "test-application"})

        results = rule.get_services()
        assert len(results) == 1

        self.install.date_deleted = timezone.now()
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.install.save()

        results = rule.get_services()
        assert len(results) == 0


class TestSendIncidentAlertNotification(TestCase):
    def setUp(self) -> None:
        self.project = self.create_project(organization=self.organization)
        self.sentry_app = self.create_sentry_app(organization=self.organization)
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="level:error",
            aggregate="count()",
            time_window=timedelta(minutes=10),
            resolution=timedelta(minutes=1),
            environment=None,
        )
        group = self.create_group(project=self.project, type=MetricIssue.type_id)
        open_period = GroupOpenPeriod.objects.get(group=group)
        self.detector = self.create_detector(project=self.project)
        self.alert_context = AlertContext(
            name="Test Alert",
            action_identifier_id=self.detector.id,
            threshold_type=AlertRuleThresholdType.ABOVE,
            detection_type=AlertRuleDetectionType.STATIC,
            comparison_delta=None,
            sensitivity=None,
            alert_threshold=None,
            resolve_threshold=None,
        )
        self.metric_issue_context = MetricIssueContext(
            id=group.id,
            open_period_identifier=open_period.id,
            snuba_query=snuba_query,
            subscription=None,
            new_status=IncidentStatus.CRITICAL,
            metric_value=100.0,
            group=group,
            title=group.title,
        )
        self.incident_serialized_response = cast(IncidentSerializerResponse, {})
        self.notification_context = NotificationContext(
            id=1,
            sentry_app_id=str(self.sentry_app.id),
        )
        self.notification_uuid = str(uuid4())

    @patch("sentry.rules.actions.notify_event_service.send_metric_alert_webhook")
    def test_dispatches_task_with_correct_kwargs(self, mock_task: MagicMock) -> None:
        send_incident_alert_notification(
            notification_context=self.notification_context,
            alert_context=self.alert_context,
            metric_issue_context=self.metric_issue_context,
            incident_serialized_response=self.incident_serialized_response,
            organization=self.organization,
            project_id=self.project.id,
            notification_uuid=self.notification_uuid,
        )

        mock_task.delay.assert_called_once()
        call_kwargs = mock_task.delay.call_args.kwargs
        assert call_kwargs["sentry_app_id"] == self.sentry_app.id
        assert call_kwargs["new_status"] == IncidentStatus.CRITICAL.value
        assert call_kwargs["organization_id"] == self.organization.id
        assert call_kwargs["project_id"] == self.project.id
        assert call_kwargs["alert_id"] == self.detector.id
        assert call_kwargs["notification_uuid"] == self.notification_uuid

        attachment = json.loads(call_kwargs["incident_attachment_json"])
        assert "metric_alert" in attachment
        assert attachment["detector_id"] == str(self.detector.id)
        assert "description_title" in attachment
        assert "description_text" in attachment
        assert "web_url" in attachment

    @patch("sentry.rules.actions.notify_event_service.send_metric_alert_webhook")
    def test_raises_when_sentry_app_id_is_none(self, mock_task: MagicMock) -> None:
        notification_context_no_app = NotificationContext(id=1, sentry_app_id=None)

        with pytest.raises(ValueError, match="Sentry app ID is required"):
            send_incident_alert_notification(
                notification_context=notification_context_no_app,
                alert_context=self.alert_context,
                metric_issue_context=self.metric_issue_context,
                incident_serialized_response=self.incident_serialized_response,
                organization=self.organization,
                project_id=self.project.id,
                notification_uuid=self.notification_uuid,
            )

        mock_task.delay.assert_not_called()

    @patch("sentry.utils.sentry_apps.webhooks.safe_urlopen")
    def test_end_to_end_sends_webhook(self, safe_urlopen: MagicMock) -> None:
        safe_urlopen.return_value = MagicMock(status_code=200, headers={})
        install = self.create_sentry_app_installation(
            organization=self.organization, slug=self.sentry_app.slug
        )

        with self.tasks():
            send_incident_alert_notification(
                notification_context=self.notification_context,
                alert_context=self.alert_context,
                metric_issue_context=self.metric_issue_context,
                incident_serialized_response=self.incident_serialized_response,
                organization=self.organization,
                project_id=self.project.id,
                notification_uuid=self.notification_uuid,
            )

        safe_urlopen.assert_called_once()
        _, call_kwargs = safe_urlopen.call_args
        body = json.loads(call_kwargs["data"])
        assert body["action"] == "critical"
        assert body["installation"]["uuid"] == install.uuid
