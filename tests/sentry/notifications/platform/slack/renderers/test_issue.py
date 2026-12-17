from __future__ import annotations

import uuid
from typing import Any

import pytest

from sentry.eventstore.models import GroupEvent
from sentry.grouping.grouptype import ErrorGroupType
from sentry.models.group import Group
from sentry.notifications.notification_action.utils import issue_notification_data_factory
from sentry.notifications.platform.slack.provider import SlackNotificationProvider, SlackRenderable
from sentry.notifications.platform.slack.renderers.issue import IssueSlackRenderer
from sentry.notifications.platform.templates.issue import (
    IssueNotificationData,
    IssueNotificationTemplate,
    SerializableRuleProxy,
)
from sentry.notifications.platform.templates.seer import SeerAutofixError
from sentry.notifications.platform.tracking import (
    TRACKING_KILLSWITCH_OPTION_KEY,
    NotificationLinkDecorator,
)
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options
from sentry.testutils.notifications.platform import MockNotification
from sentry.utils import json
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.types import ActionInvocation, WorkflowEventData
from tests.sentry.issues.test_utils import OccurrenceTestMixin


def render_issue(
    data: NotificationData, rendered_template: NotificationRenderedTemplate
) -> SlackRenderable:
    return IssueSlackRenderer.render(
        data=data,
        rendered_template=rendered_template,
        link_decorator=NotificationLinkDecorator(data=data, provider=NotificationProviderKey.SLACK),
    )


class IssueAlertInvocationMixin(TestCase):
    def _create_invocation(
        self,
        *,
        tags: list[str] | None = None,
        notes: str = "",
        notification_uuid: str = "test-uuid",
        event_data: dict[str, Any] | None = None,
    ) -> ActionInvocation:
        integration = self.create_integration(
            organization=self.organization,
            external_id="T12345",
            provider="slack",
            name="Test Slack",
        )
        detector = self.create_detector(
            project=self.project,
            name="Test Detector",
            type=ErrorGroupType.slug,
        )
        workflow = self.create_workflow(organization=self.organization, name="Test Workflow")
        action = self.create_action(
            type=Action.Type.SLACK,
            data={"tags": ", ".join(tags) if tags else "", "notes": notes},
            config={
                "target_identifier": "C12345",
                "target_display": "#test-channel",
                "target_type": 0,
            },
            integration_id=integration.id,
        )
        event = self.store_event(
            data=event_data or {"message": "test event"},
            project_id=self.project.id,
        )
        group = event.group
        assert group is not None
        group_event = event.for_group(group)

        return ActionInvocation(
            event_data=WorkflowEventData(event=group_event, group=group),
            action=action,
            detector=detector,
            notification_uuid=notification_uuid,
            workflow_id=workflow.id,
        )


class IssueNotificationDataTest(IssueAlertInvocationMixin, OccurrenceTestMixin):
    def test_rule_proxy_is_frozen(self) -> None:
        proxy = SerializableRuleProxy(label="Test Detector", workflow_id=1)

        with pytest.raises(TypeError):
            proxy.workflow_id = 2  # type: ignore[misc]

    def test_rule_proxy_round_trips_with_previous_release(self) -> None:
        # Payloads from the previous release include a bogus `model_config` key, and
        # workers on that release still require `id`, `data`, and `project_id`.
        previous = {
            "id": 1,
            "label": "Test Detector",
            "data": {"actions": [{"workflow_id": 2}]},
            "project_id": self.project.id,
            "workflow_id": 2,
            "legacy_rule_id": None,
            "environment_id": None,
            "model_config": {"frozen": True},
        }
        proxy = SerializableRuleProxy.parse_obj(previous)
        assert proxy.to_notification_origin().workflow_id == 2

        serialized = json.loads(proxy.json())
        assert "model_config" not in serialized
        assert {"id", "data", "project_id"} <= serialized.keys()

    def test_source(self) -> None:
        data = IssueNotificationData(
            organization_id=1,
            group_id=self.group.id,
            rule=SerializableRuleProxy(label="Test Detector", workflow_id=1),
        )
        assert data.source == NotificationSource.ISSUE

    def test_from_action_invocation(self) -> None:
        invocation = self._create_invocation(
            tags=["environment", "level"], notes="test note", notification_uuid="test-uuid-123"
        )

        result = issue_notification_data_factory(invocation)

        assert result.source == NotificationSource.ISSUE
        assert result.group_id == invocation.event_data.require_group().id
        assert isinstance(invocation.event_data.event, GroupEvent)
        assert result.event_id == invocation.event_data.event.event_id
        assert result.notification_uuid == "test-uuid-123"
        assert isinstance(result.rule, SerializableRuleProxy)
        assert result.rule.id == invocation.action.id
        assert result.rule.label == "Test Workflow"
        assert result.rule.workflow_id == invocation.workflow_id
        assert result.tags == ["environment", "level"]
        assert result.notes == "test note"
        assert len(result.rule.data["actions"]) == 1
        action_blob = result.rule.data["actions"][0]
        assert (
            action_blob["id"] == "sentry.integrations.slack.notify_action.SlackNotifyServiceAction"
        )
        assert action_blob["workspace"] == invocation.action.integration_id
        assert action_blob["channel_id"] == "C12345"
        assert action_blob["channel"] == "#test-channel"
        assert result.rule.project_id == self.project.id

    def test_from_action_invocation_empty_tags(self) -> None:
        invocation = self._create_invocation(tags=[], notes="")

        result = issue_notification_data_factory(invocation)

        assert result.source == NotificationSource.ISSUE
        assert isinstance(invocation.event_data.event, GroupEvent)
        assert result.event_id == invocation.event_data.event.event_id
        assert result.tags is None
        assert len(result.rule.data["actions"]) == 1
        action_blob = result.rule.data["actions"][0]
        assert (
            action_blob["id"] == "sentry.integrations.slack.notify_action.SlackNotifyServiceAction"
        )
        assert action_blob["workspace"] == invocation.action.integration_id
        assert action_blob["channel_id"] == "C12345"
        assert action_blob["channel"] == "#test-channel"

    def test_from_action_invocation_carries_occurrence_id(self) -> None:
        invocation = self._create_invocation()
        _, group_info = self.process_occurrence(
            event_id=uuid.uuid4().hex,
            project_id=self.project.id,
            event_data={"timestamp": before_now(minutes=1).isoformat()},
        )
        assert group_info is not None
        event = group_info.group.get_latest_event()
        assert isinstance(event, GroupEvent) and event.occurrence_id is not None
        invocation = ActionInvocation(
            event_data=WorkflowEventData(event=event, group=group_info.group),
            action=invocation.action,
            detector=invocation.detector,
            notification_uuid=invocation.notification_uuid,
            workflow_id=invocation.workflow_id,
        )

        result = issue_notification_data_factory(invocation)

        assert result.occurrence_id == event.occurrence_id


class IssueAlertNotificationTemplateTest(TestCase):
    def test_render_example(self) -> None:
        template = IssueNotificationTemplate()
        result = template.render_example()
        assert isinstance(result, NotificationRenderedTemplate)
        assert result.subject == "Issue Alert"

    def test_hide_from_debugger(self) -> None:
        assert IssueNotificationTemplate.hide_from_debugger is True


@override_options({TRACKING_KILLSWITCH_OPTION_KEY: [NotificationSource.ISSUE]})
class IssueSlackRendererTest(IssueAlertInvocationMixin):
    def test_render_raises_on_invalid_data(self) -> None:
        invalid_data = SeerAutofixError(organization_id=1, error_message="test")
        rendered_template = NotificationRenderedTemplate(subject="test", body=[])

        with pytest.raises(ValueError, match="does not support"):
            render_issue(
                data=invalid_data,
                rendered_template=rendered_template,
            )

    def _build_expected_blocks(
        self,
        *,
        group: Group,
        workflow_id: int,
        notification_uuid: str,
        title: str = "test event",
        rule_label: str = "Test Workflow",
        notes: str | None = None,
        tags: list[str] | None = None,
    ) -> SlackRenderable:
        """Build the expected SlackRenderable for a rendered issue alert."""
        org_slug = self.organization.slug
        org_id = self.organization.id
        project_slug = self.project.slug
        project_id = self.project.id
        group_id = group.id
        block_id = json.dumps({"issue": group_id, "workflow": workflow_id})

        issue_url = (
            f"http://testserver/organizations/{org_slug}/issues/{group_id}/"
            f"?referrer=slack&notification_uuid={notification_uuid}"
            f"&workflow_id={workflow_id}&alert_type=issue"
        )
        alert_url = f"http://testserver/organizations/{org_slug}/monitors/alerts/{workflow_id}/"
        project_url = f"http://testserver/organizations/{org_slug}/issues/?project={project_id}"

        blocks: list[Any] = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f":red_circle: <{issue_url}|*{title}*>",
                },
                "block_id": block_id,
            },
        ]

        if tags:
            tags_text = ", ".join(tags)
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"{tags_text}"},
                    "block_id": json.dumps(
                        {
                            "issue": group_id,
                            "workflow": workflow_id,
                            "block": "tags",
                        },
                    ),
                }
            )

        blocks.append(
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "State: *New*   First Seen: *Just now*"}],
            }
        )

        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Resolve"},
                        "action_id": f"status::{org_id}::{project_id}",
                        "value": "resolved",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Archive"},
                        "action_id": f"archive_dialog::{org_id}::{project_id}",
                        "value": "archive_dialog",
                    },
                    {
                        "type": "external_select",
                        "placeholder": {
                            "type": "plain_text",
                            "text": "Select Assignee...",
                            "emoji": True,
                        },
                        "action_id": f"assign::{org_id}::{project_id}",
                    },
                ],
            }
        )

        if notes:
            blocks.append(
                {"type": "section", "text": {"type": "mrkdwn", "text": f"notes: {notes}"}}
            )

        blocks.append(
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": (
                            f"Project: <{project_url}|{project_slug}>"
                            f"    Alert: <{alert_url}|{rule_label}>"
                            f"    Short ID: {group.qualified_short_id}"
                        ),
                    }
                ],
            }
        )

        return SlackRenderable(
            blocks=blocks,
            text=f"[{project_slug}] {title}",
        )

    def test_render_produces_blocks(self) -> None:
        invocation = self._create_invocation()
        data = issue_notification_data_factory(invocation)
        rendered_template = NotificationRenderedTemplate(subject="Issue Alert", body=[])

        result = render_issue(
            data=data,
            rendered_template=rendered_template,
        )

        assert isinstance(invocation.event_data.event, GroupEvent)
        assert result == self._build_expected_blocks(
            group=invocation.event_data.require_group(),
            workflow_id=invocation.workflow_id,
            notification_uuid=invocation.notification_uuid,
        )

    def test_render_with_notes(self) -> None:
        invocation = self._create_invocation(notes="important note")
        data = issue_notification_data_factory(invocation)
        rendered_template = NotificationRenderedTemplate(subject="Issue Alert", body=[])

        result = render_issue(
            data=data,
            rendered_template=rendered_template,
        )

        assert isinstance(invocation.event_data.event, GroupEvent)
        assert result == self._build_expected_blocks(
            group=invocation.event_data.require_group(),
            workflow_id=invocation.workflow_id,
            notification_uuid=invocation.notification_uuid,
            notes="important note",
        )

    def test_render_with_tags(self) -> None:
        invocation = self._create_invocation(
            tags=["level"],
            event_data={"message": "tagged event", "level": "error"},
        )
        data = issue_notification_data_factory(invocation)
        rendered_template = NotificationRenderedTemplate(subject="Issue Alert", body=[])

        result = render_issue(
            data=data,
            rendered_template=rendered_template,
        )

        assert isinstance(invocation.event_data.event, GroupEvent)
        assert result == self._build_expected_blocks(
            group=invocation.event_data.require_group(),
            workflow_id=invocation.workflow_id,
            notification_uuid=invocation.notification_uuid,
            title="tagged event",
            tags=["level: `error`  "],
        )


class IssueAlertProviderDispatchTest(TestCase):
    def test_provider_returns_issue_renderer(self) -> None:
        data = IssueNotificationData(
            organization_id=1,
            group_id=self.group.id,
            rule=SerializableRuleProxy(label="Test Detector", workflow_id=1),
        )
        renderer = SlackNotificationProvider.get_renderer(data=data)
        assert renderer is IssueSlackRenderer

    def test_provider_returns_default_for_unregistered_source(self) -> None:
        data = MockNotification(message="test")
        renderer = SlackNotificationProvider.get_renderer(data=data)
        assert renderer is SlackNotificationProvider.default_renderer
