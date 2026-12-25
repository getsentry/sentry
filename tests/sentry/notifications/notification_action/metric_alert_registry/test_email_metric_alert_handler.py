import uuid
from dataclasses import asdict
from datetime import timedelta
from typing import Any, cast
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.db import connections, router
from django.test.utils import CaptureQueriesContext

from sentry.incidents.action_handlers import generate_incident_trigger_email_context
from sentry.incidents.models.alert_rule import AlertRuleDetectionType, AlertRuleThresholdType
from sentry.incidents.models.incident import IncidentStatus, TriggerStatus
from sentry.incidents.typings.metric_detector import (
    AlertContext,
    MetricIssueContext,
    NotificationContext,
    OpenPeriodContext,
)
from sentry.models.activity import Activity
from sentry.models.groupassignee import GroupAssignee
from sentry.models.groupopenperiod import create_open_period, get_latest_open_period
from sentry.models.organization import Organization
from sentry.models.team import Team
from sentry.notifications.models.notificationaction import ActionTarget
from sentry.notifications.notification_action.metric_alert_registry import EmailMetricAlertHandler
from sentry.notifications.notification_action.metric_alert_registry.handlers.email_metric_alert_handler import (
    get_target,
)
from sentry.notifications.notification_action.metric_alert_registry.handlers.utils import (
    get_detector_serializer,
)
from sentry.notifications.types import FallthroughChoiceType
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.types.activity import ActivityType
from sentry.workflow_engine.models import Action, IncidentGroupOpenPeriod
from sentry.workflow_engine.types import ActionInvocation, DetectorPriorityLevel, WorkflowEventData
from tests.sentry.notifications.notification_action.test_metric_alert_registry_handlers import (
    MetricAlertHandlerBase,
)

_UnpackedSendAlert = tuple[
    NotificationContext, AlertContext, MetricIssueContext, OpenPeriodContext, Organization, str
]


class TestEmailMetricAlertHandler(MetricAlertHandlerBase):
    def unpack_kwargs(self, mock_send_alert: mock.MagicMock) -> _UnpackedSendAlert:
        return cast(_UnpackedSendAlert, super().unpack_kwargs(mock_send_alert))

    def setUp(self) -> None:
        self.create_models()
        self.action = self.create_action(
            type=Action.Type.EMAIL,
            integration_id=None,
            config={
                "target_identifier": str(self.user.id),
                "target_type": ActionTarget.USER,
            },
        )

        self.handler = EmailMetricAlertHandler()

    def test_get_target_team_in_org(self) -> None:
        organization = self.detector.linked_project.organization
        team = self.create_team(organization=organization)
        notification_context = NotificationContext(
            id=self.action.id,
            target_identifier=str(team.id),
            target_type=ActionTarget.TEAM,
        )
        assert get_target(organization, notification_context) == team

    def test_get_target_team_foreign_org(self) -> None:
        organization = self.detector.linked_project.organization
        other_org = self.create_organization()
        other_team = self.create_team(organization=other_org)
        notification_context = NotificationContext(
            id=self.action.id,
            target_identifier=str(other_team.id),
            target_type=ActionTarget.TEAM,
        )
        assert get_target(organization, notification_context) is None
        # The foreign team still exists; it simply isn't reachable cross-org.
        assert Team.objects.filter(id=other_team.id).exists()

    @mock.patch(
        "sentry.notifications.notification_action.metric_alert_registry.handlers.email_metric_alert_handler.email_users"
    )
    @freeze_time("2021-01-01 00:00:00")
    def test_send_alert(self, mock_email_users: mock.MagicMock) -> None:
        notification_context = NotificationContext.from_action_model(self.action)
        assert self.group_event.occurrence is not None
        assert self.group_event.occurrence.priority is not None
        alert_context = AlertContext.from_workflow_engine_models(
            self.detector,
            self.evidence_data,
            self.group_event.group.status,
            DetectorPriorityLevel(self.group_event.occurrence.priority),
        )
        metric_issue_context = MetricIssueContext.from_group_event(
            self.group,
            self.evidence_data,
            DetectorPriorityLevel(self.group_event.occurrence.priority),
        )
        open_period_context = OpenPeriodContext.from_group(self.group)
        notification_uuid = str(uuid.uuid4())

        self.handler.send_alert(
            notification_context=notification_context,
            alert_context=alert_context,
            metric_issue_context=metric_issue_context,
            open_period_context=open_period_context,
            trigger_status=TriggerStatus.ACTIVE,
            project=self.detector.linked_project,
            organization=self.detector.linked_project.organization,
            notification_uuid=notification_uuid,
        )

        mock_email_users.assert_called_once_with(
            metric_issue_context=metric_issue_context,
            open_period_context=open_period_context,
            alert_context=alert_context,
            detector_serialized_response=get_detector_serializer(self.detector),
            trigger_status=TriggerStatus.ACTIVE,
            targets=[(self.user.id, self.user.email)],
            project=self.detector.linked_project,
            notification_uuid=notification_uuid,
        )

    @mock.patch(
        "sentry.notifications.notification_action.metric_alert_registry.EmailMetricAlertHandler.send_alert"
    )
    @freeze_time("2021-01-01 00:00:00")
    def test_invoke_legacy_registry(self, mock_send_alert: mock.MagicMock) -> None:
        notification_uuid = str(uuid.uuid4())

        invocation = ActionInvocation(
            event_data=self.event_data,
            action=self.action,
            detector=self.detector,
            notification_uuid=notification_uuid,
            workflow_id=self.workflow.id,
        )

        self.handler.invoke_legacy_registry(invocation)

        assert mock_send_alert.call_count == 1
        (
            notification_context,
            alert_context,
            metric_issue_context,
            open_period_context,
            organization,
            notification_uuid,
        ) = self.unpack_kwargs(mock_send_alert)

        self.assert_notification_context(
            notification_context,
            integration_id=None,
            target_identifier=str(self.user.id),
            target_display=None,
            target_type=ActionTarget.USER,
            sentry_app_config=None,
            sentry_app_id=None,
            workflow_id=self.workflow.id,
            workflow_name=self.workflow.name,
        )

        self.assert_alert_context(
            alert_context,
            name=self.detector.name,
            action_identifier_id=self.detector.id,
            threshold_type=AlertRuleThresholdType.ABOVE,
            detection_type=AlertRuleDetectionType.STATIC,
            comparison_delta=None,
            alert_threshold=self.evidence_data.conditions[0]["comparison"],
        )

        self.assert_metric_issue_context(
            metric_issue_context,
            open_period_identifier=self.open_period.id,
            snuba_query=self.snuba_query,
            new_status=IncidentStatus.CRITICAL,
            metric_value=123.45,
            group=self.group_event.group,
            title=self.group_event.group.title,
            subscription=self.subscription,
        )

        self.assert_open_period_context(
            open_period_context,
            id=self.open_period.id,
            date_started=self.group_event.group.first_seen,
            date_closed=None,
        )

        assert organization == self.detector.linked_project.organization
        assert isinstance(notification_uuid, str)

    def test_send_rendered_email_without_legacy_incident(self) -> None:
        assert not IncidentGroupOpenPeriod.objects.filter(
            group_open_period=self.open_period
        ).exists()
        notification_uuid = str(uuid.uuid4())
        invocation = ActionInvocation(
            event_data=self.event_data,
            action=self.action,
            detector=self.detector,
            notification_uuid=notification_uuid,
            workflow_id=self.workflow.id,
        )

        with self.tasks():
            self.handler.invoke_legacy_registry(invocation)

        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert message.to == [self.user.email]
        assert isinstance(message, EmailMultiAlternatives)
        assert isinstance(message.alternatives[0][0], str)
        html = BeautifulSoup(message.alternatives[0][0], "html.parser")
        title_link = html.select_one("a.alert-title-link")
        assert title_link is not None
        link = str(title_link["href"])
        assert link in message.body
        url = urlsplit(link)
        assert url.scheme == "http"
        assert url.netloc == "testserver"
        assert url.path == f"/organizations/{self.organization.slug}/issues/{self.group.id}/"
        assert parse_qs(url.query) == {
            "openPeriod": [str(self.open_period.id)],
            "referrer": ["metric_alert_email"],
            "notification_uuid": [notification_uuid],
        }

    def _invoke_issue_owners_action(self, fallthrough_type: str | None) -> None:
        action = self.create_action(
            type=Action.Type.EMAIL,
            integration_id=None,
            config={"target_identifier": None, "target_type": ActionTarget.ISSUE_OWNERS},
            data={"fallthrough_type": fallthrough_type} if fallthrough_type else {},
        )
        invocation = ActionInvocation(
            event_data=self.event_data,
            action=action,
            detector=self.detector,
            notification_uuid=str(uuid.uuid4()),
            workflow_id=self.workflow.id,
        )
        with self.tasks():
            self.handler.invoke_legacy_registry(invocation)

    def test_issue_owners_falls_back_to_active_members(self) -> None:
        # Nobody is assigned, so the fallthrough decides who is emailed.
        self._invoke_issue_owners_action(FallthroughChoiceType.ACTIVE_MEMBERS.value)
        assert [message.to for message in mail.outbox] == [[self.user.email]]

    def test_issue_owners_falls_back_to_all_members(self) -> None:
        other_user = self.create_user(email="other-member@example.com")
        self.create_member(user=other_user, organization=self.organization, teams=[self.team])
        self._invoke_issue_owners_action(FallthroughChoiceType.ALL_MEMBERS.value)
        assert sorted(message.to[0] for message in mail.outbox) == sorted(
            [self.user.email, other_user.email]
        )

    def test_issue_owners_emails_only_the_assigned_user(self) -> None:
        assignee = self.create_user(email="assignee@example.com")
        self.create_member(user=assignee, organization=self.organization, teams=[self.team])
        GroupAssignee.objects.create(group=self.group, project=self.project, user_id=assignee.id)

        self._invoke_issue_owners_action(FallthroughChoiceType.ACTIVE_MEMBERS.value)
        assert [message.to for message in mail.outbox] == [[assignee.email]]

    def test_issue_owners_emails_only_the_assigned_team(self) -> None:
        team_member = self.create_user(email="team-member@example.com")
        assigned_team = self.create_team(organization=self.organization)
        self.create_member(user=team_member, organization=self.organization, teams=[assigned_team])
        self.project.add_team(assigned_team)
        GroupAssignee.objects.create(group=self.group, project=self.project, team=assigned_team)

        self._invoke_issue_owners_action(FallthroughChoiceType.ACTIVE_MEMBERS.value)
        assert [message.to for message in mail.outbox] == [[team_member.email]]

    def test_issue_owners_fallthrough_no_one(self) -> None:
        self._invoke_issue_owners_action(FallthroughChoiceType.NO_ONE.value)
        assert mail.outbox == []

    def test_issue_owners_without_fallthrough_sends_nothing(self) -> None:
        self._invoke_issue_owners_action(None)
        assert mail.outbox == []

    def test_send_rendered_email_with_enhanced_privacy(self) -> None:
        self.organization.flags.enhanced_privacy = True
        self.organization.save()
        invocation = ActionInvocation(
            event_data=self.event_data,
            action=self.action,
            detector=self.detector,
            notification_uuid=str(uuid.uuid4()),
            workflow_id=self.workflow.id,
        )

        with self.tasks():
            self.handler.invoke_legacy_registry(invocation)

        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert isinstance(message, EmailMultiAlternatives)
        assert isinstance(message.alternatives[0][0], str)
        html = BeautifulSoup(message.alternatives[0][0], "html.parser")
        title_link = html.select_one("a.alert-title-link")
        assert title_link is not None
        link = str(title_link["href"])

        assert html.select_one("table.alert-details") is None
        notices = html.select("div.notice")
        assert len(notices) == 1
        assert "Details about this alert" in notices[0].get_text()
        assert message.body.count("enhanced privacy") == 1
        assert link in message.body
        assert "Threshold:" not in message.body

    @mock.patch(
        "sentry.notifications.notification_action.metric_alert_registry.EmailMetricAlertHandler.send_alert"
    )
    @freeze_time("2021-01-01 00:00:00")
    def test_invoke_legacy_registry_with_activity(self, mock_send_alert: mock.MagicMock) -> None:
        # Create an Activity instance with evidence data and priority
        activity_data = asdict(self.evidence_data)

        activity = Activity(
            project=self.project,
            group=self.group,
            type=ActivityType.SET_RESOLVED.value,
            data=activity_data,
        )
        activity.save()

        # Create event data with Activity instead of GroupEvent
        event_data_with_activity = WorkflowEventData(
            event=activity,
            workflow_env=self.workflow.environment,
            group=self.group,
        )

        notification_uuid = str(uuid.uuid4())

        invocation = ActionInvocation(
            event_data=event_data_with_activity,
            action=self.action,
            detector=self.detector,
            notification_uuid=notification_uuid,
            workflow_id=self.workflow.id,
        )

        self.handler.invoke_legacy_registry(invocation)

        assert mock_send_alert.call_count == 1
        (
            notification_context,
            alert_context,
            metric_issue_context,
            open_period_context,
            organization,
            notification_uuid,
        ) = self.unpack_kwargs(mock_send_alert)

        # Verify that the same data is extracted from Activity.data as from GroupEvent.occurrence.evidence_data
        self.assert_notification_context(
            notification_context,
            integration_id=None,
            target_identifier=str(self.user.id),
            target_display=None,
            target_type=ActionTarget.USER,
            sentry_app_config=None,
            sentry_app_id=None,
            workflow_id=self.workflow.id,
            workflow_name=self.workflow.name,
        )

        self.assert_alert_context(
            alert_context,
            name=self.detector.name,
            action_identifier_id=self.detector.id,
            threshold_type=AlertRuleThresholdType.BELOW,
            detection_type=AlertRuleDetectionType.STATIC,
            comparison_delta=None,
            alert_threshold=self.evidence_data.conditions[2]["comparison"],
        )

        self.assert_metric_issue_context(
            metric_issue_context,
            open_period_identifier=self.open_period.id,
            snuba_query=self.snuba_query,
            new_status=IncidentStatus.CLOSED,
            metric_value=123.45,
            group=self.group,
            title=self.group.title,
            subscription=self.subscription,
        )

        self.assert_open_period_context(
            open_period_context,
            id=self.open_period.id,
            date_started=self.group.first_seen,
            date_closed=None,
        )

        assert organization == self.detector.linked_project.organization
        assert isinstance(notification_uuid, str)


class TestMetricAlertEmailLinks(MetricAlertHandlerBase):
    def setUp(self) -> None:
        self.create_models()
        self.metric_issue_context = MetricIssueContext.from_group_event(
            self.group, self.evidence_data, DetectorPriorityLevel.HIGH
        )
        self.open_period_context = OpenPeriodContext.from_group(self.group)
        self.alert_context = AlertContext.from_workflow_engine_models(
            self.detector, self.evidence_data, self.group.status, DetectorPriorityLevel.HIGH
        )

    def generate_context(
        self,
        notification_uuid: str | None = "test-notification-uuid",
        trigger_status: TriggerStatus = TriggerStatus.ACTIVE,
    ) -> dict[str, Any]:
        return generate_incident_trigger_email_context(
            project=self.project,
            organization=self.organization,
            metric_issue_context=self.metric_issue_context,
            alert_context=self.alert_context,
            open_period_context=self.open_period_context,
            trigger_status=trigger_status,
            trigger_threshold=self.alert_context.alert_threshold,
            notification_uuid=notification_uuid,
        )

    def test_resolved_link_keeps_original_period_without_legacy_lookup(self) -> None:
        self.create_incident_group_open_period(
            group_open_period=self.open_period,
            incident_id=123,
            incident_identifier=42,
        )
        self.open_period.close_open_period(self.open_period.date_started + timedelta(seconds=1))
        self.open_period_context = OpenPeriodContext.from_group(self.group)
        self.metric_issue_context.new_status = IncidentStatus.CLOSED
        # Another opening must not change the period captured for this resolved notification.
        create_open_period(self.group, self.open_period.date_started + timedelta(seconds=2))
        latest_open_period = get_latest_open_period(self.group)
        assert latest_open_period is not None
        assert latest_open_period.id != self.open_period_context.id

        with CaptureQueriesContext(
            connections[router.db_for_read(IncidentGroupOpenPeriod)]
        ) as queries:
            context = self.generate_context(
                notification_uuid=None, trigger_status=TriggerStatus.RESOLVED
            )

        assert not any(IncidentGroupOpenPeriod._meta.db_table in query["sql"] for query in queries)
        url = urlsplit(context["link"])
        assert url.path == f"/organizations/{self.organization.slug}/issues/{self.group.id}/"
        assert parse_qs(url.query) == {
            "openPeriod": [str(self.open_period_context.id)],
            "referrer": ["metric_alert_email"],
        }

    @with_feature("system:multi-region")
    def test_dynamic_alert_link_on_customer_domain(self) -> None:
        self.alert_context.detection_type = AlertRuleDetectionType.DYNAMIC

        context = self.generate_context()

        url = urlsplit(context["link"])
        assert url.scheme == "http"
        assert url.netloc == f"{self.organization.slug}.testserver"
        assert url.path == f"/issues/{self.group.id}/"
        assert parse_qs(url.query) == {
            "openPeriod": [str(self.open_period.id)],
            "referrer": ["metric_alert_email"],
            "type": ["anomaly_detection"],
            "notification_uuid": ["test-notification-uuid"],
        }
