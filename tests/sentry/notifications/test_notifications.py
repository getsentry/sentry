import logging
import uuid
from time import time
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import meteorjson as orjson
import responses
from django.core import mail
from django.core.mail.message import EmailMultiAlternatives
from django.db.models import F
from django.utils import timezone
from sentry_relay.processing import parse_release
from slack_sdk.web import SlackResponse

from sentry.event_manager import EventManager
from sentry.eventstream.types import EventStreamEventType
from sentry.grouping.grouptype import ErrorGroupType
from sentry.integrations.slack.analytics import SlackIntegrationNotificationSent
from sentry.mail.analytics import EmailNotificationSent
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.organization import Organization
from sentry.notifications.models.notificationsettingoption import NotificationSettingOption
from sentry.notifications.notifications.activity.assigned import AssignedActivityNotification
from sentry.notifications.notifications.activity.regression import RegressionActivityNotification
from sentry.silo.base import SiloMode
from sentry.tasks.post_process import post_process_group
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.analytics import assert_any_analytics_event
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.testutils.skips import requires_snuba
from sentry.types.activity import ActivityType
from sentry.users.models.identity import Identity, IdentityStatus
from sentry.users.models.user_option import UserOption
from sentry.utils import json
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.typings.notification_action import ActionTarget

pytestmark = [requires_snuba]


def make_event(**kwargs: object) -> dict[str, object]:
    result: dict[str, object] = {
        "event_id": uuid.uuid1().hex,
        "level": logging.ERROR,
        "logger": "default",
        "tags": [],
    }
    result.update(kwargs)
    return result


def get_attachment() -> tuple[dict[str, object], str]:
    assert len(responses.calls) >= 1
    data = parse_qs(responses.calls[0].request.body)
    assert "text" in data
    assert "attachments" in data
    attachments = json.loads(data["attachments"][0])

    assert len(attachments) == 1
    return attachments[0], data["text"][0]


def get_notification_uuid(url: str) -> str:
    query_params = parse_qs(urlparse(url).query)
    notification_uuid = query_params["notification_uuid"][0].split("|")[0]
    assert len(notification_uuid) > 1
    return notification_uuid


@control_silo_test
@patch(
    "slack_sdk.web.client.WebClient.chat_postMessage",
    return_value=SlackResponse(
        client=None,
        http_verb="POST",
        api_url="https://slack.com/api/chat.postMessage",
        req_args={},
        data={"ok": True},
        headers={},
        status_code=200,
    ),
)
class ActivityNotificationTest(APITestCase):
    """
    Enable Slack AND email notification settings for a user
    """

    def setUp(self) -> None:
        self.integration, _ = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="slack",
            name="Team A",
            external_id="TXXXXXXX1",
            metadata={
                "access_token": "xoxp-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "installation_type": "born_as_bot",
            },
        )
        self.idp = self.create_identity_provider(type="slack", external_id="TXXXXXXX1")
        self.identity = Identity.objects.create(
            external_id="UXXXXXXX1",
            idp=self.idp,
            user=self.user,
            status=IdentityStatus.VALID,
            scopes=[],
        )
        UserOption.objects.create(user=self.user, key="self_notifications", value="1")
        self.login_as(self.user)
        # modify settings
        for type in ["workflow", "deploy", "alerts"]:
            NotificationSettingOption.objects.create(
                user_id=self.user.id,
                scope_type="user",
                scope_identifier=self.user.id,
                type=type,
                value="always",
            )
        self.name = self.user.get_display_name()
        self.short_id = self.group.qualified_short_id

    def test_sends_note_notification(self, mock_post: MagicMock) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when a comment is created on an issue.
        """

        # leave a comment
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/comments/"
        with assume_test_silo_mode(SiloMode.CELL):
            with self.tasks():
                response = self.client.post(url, format="json", data={"text": "blah blah"})
            assert response.status_code == 201, response.content

        msg = mail.outbox[0]
        assert isinstance(msg, EmailMultiAlternatives)
        # check the txt version
        assert "blah blah" in msg.body
        # check the html version
        assert isinstance(msg.alternatives[0][0], str)
        assert "blah blah</p></div>" in msg.alternatives[0][0]

        blocks = orjson.loads(mock_post.call_args.kwargs["blocks"])
        block = blocks[1]["text"]["text"]
        footer = blocks[2]["elements"][0]["text"]
        text = mock_post.call_args.kwargs["text"]

        # check the Slack version
        assert text == f"New comment by {self.name}"
        assert self.group.title in block
        title_link = block  # removes emoji and <>
        notification_uuid = get_notification_uuid(block)
        assert (
            f"http://testserver/organizations/{self.organization.slug}/issues/{self.group.id}/?referrer=note_activity-slack&notification_uuid={notification_uuid}"
        ) in title_link
        assert title_link.split("\n")[-1] == "blah blah"
        assert (
            footer
            == f"{self.project.slug} | <http://testserver/settings/account/notifications/workflow/?referrer=note_activity-slack-user&notification_uuid={notification_uuid}&organizationId={self.organization.id}|Notification Settings>"
        )

    def test_sends_unassignment_notification(self, mock_post: MagicMock) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when an issue is unassigned.
        """
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/"
        with assume_test_silo_mode(SiloMode.CELL):
            GroupAssignee.objects.create(
                group=self.group,
                project=self.project,
                user_id=self.user.id,
                date_added=timezone.now(),
            )
            with self.tasks():
                response = self.client.put(url, format="json", data={"assignedTo": ""})
            assert response.status_code == 200, response.content

        msg = mail.outbox[0]
        assert isinstance(msg, EmailMultiAlternatives)
        # check the txt version
        assert f"Unassigned\n\n{self.user.username} unassigned {self.short_id}" in msg.body
        # check the html version
        assert isinstance(msg.alternatives[0][0], str)
        assert f"{self.user.username}</strong> unassigned" in msg.alternatives[0][0]

        blocks = orjson.loads(mock_post.call_args.kwargs["blocks"])
        block = blocks[1]["text"]["text"]
        footer = blocks[3]["elements"][0]["text"]
        text = mock_post.call_args.kwargs["text"]

        assert text == f"Issue unassigned by {self.name}"
        assert self.group.title in block
        title_link = block[13:][1:-1]  # removes emoji and <>
        notification_uuid = get_notification_uuid(title_link)
        assert (
            footer
            == f"{self.project.slug} | <http://testserver/settings/account/notifications/workflow/?referrer=unassigned_activity-slack-user&notification_uuid={notification_uuid}&organizationId={self.organization.id}|Notification Settings>"
        )

    def test_html_escape(self, mock_post: MagicMock) -> None:
        other_user = self.create_user(name="<b>test</b>", is_staff=False, is_superuser=False)
        activity = Activity(
            project=self.project, data={"assignee": other_user.id}, group=self.group
        )
        notification = AssignedActivityNotification(activity)

        html = notification.get_context()["html_description"]

        assert "&lt;b&gt;test&lt;/b&gt;" in html
        assert "<b>test</b>" not in html

    def test_regression_html_link(self, mock_post: MagicMock) -> None:
        notification = RegressionActivityNotification(
            Activity(
                project=self.project,
                group=self.group,
                user_id=self.user.id,
                type=ActivityType.SET_REGRESSION,
                data={"version": "777"},
            )
        )
        context = notification.get_context()

        assert "as a regression in 777" in context["text_description"]
        assert "as a regression in <a href=" in context["html_description"]

    def test_regression_uses_event_metadata_not_stale_group_data(
        self, mock_post: MagicMock
    ) -> None:
        """
        When a regression notification fires, the group's in-DB metadata may still
        reflect a previous event because buffer_incr hasn't flushed. The activity
        carries a snapshot of the triggering event's metadata; the notification
        should use that instead of the (potentially stale) group data.
        """
        group = self.create_group(
            message="missing field 'name'",
            data={
                "type": "error",
                "metadata": {"type": "ValueError", "value": "missing field 'name'"},
                "title": "ValueError: missing field 'name'",
            },
        )

        notification = RegressionActivityNotification(
            Activity(
                project=self.project,
                group=group,
                user_id=self.user.id,
                type=ActivityType.SET_REGRESSION,
                data={
                    "version": "2.0.0",
                    "event_type": "error",
                    "event_metadata": {
                        "type": "ValueError",
                        "value": "timeout connecting to database",
                    },
                    "event_title": "ValueError: timeout connecting to database",
                },
            )
        )

        assert notification.group.data["metadata"]["value"] == "timeout connecting to database"
        assert notification.group.data["title"] == "ValueError: timeout connecting to database"
        assert notification.group.data["type"] == "error"

        subject = notification.get_subject()
        assert "timeout connecting to database" in subject
        assert "missing field" not in subject

    def test_regression_without_event_metadata_falls_back_to_group(
        self, mock_post: MagicMock
    ) -> None:
        """
        Old regression activities created before this fix won't have event_metadata.
        The notification should fall back to the group's data gracefully.
        """
        group = self.create_group(
            message="original error",
            data={
                "type": "error",
                "metadata": {"type": "RuntimeError", "value": "original error"},
                "title": "RuntimeError: original error",
            },
        )

        notification = RegressionActivityNotification(
            Activity(
                project=self.project,
                group=group,
                user_id=self.user.id,
                type=ActivityType.SET_REGRESSION,
                data={"version": "1.0.0"},
            )
        )

        assert notification.group.data["metadata"]["value"] == "original error"
        assert notification.group.data["title"] == "RuntimeError: original error"

        subject = notification.get_subject()
        assert "original error" in subject

    @patch("sentry.analytics.record")
    def test_sends_resolution_notification(
        self, record_analytics: MagicMock, mock_post: MagicMock
    ) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when an issue is resolved.
        """
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/"
        with assume_test_silo_mode(SiloMode.CELL):
            with self.tasks():
                response = self.client.put(url, format="json", data={"status": "resolved"})
            assert response.status_code == 200, response.content

        msg = mail.outbox[0]
        assert isinstance(msg, EmailMultiAlternatives)
        # check the txt version
        assert f"{self.user.username} marked {self.short_id} as resolved" in msg.body
        # check the html version
        assert isinstance(msg.alternatives[0][0], str)
        assert f"{self.short_id}</a> as resolved</p>" in msg.alternatives[0][0]

        blocks = orjson.loads(mock_post.call_args.kwargs["blocks"])
        block = blocks[1]["text"]["text"]
        footer = blocks[3]["elements"][0]["text"]
        text = mock_post.call_args.kwargs["text"]

        assert self.group.title in block
        title_link = block[13:][1:-1]  # removes emoji and <>
        notification_uuid = get_notification_uuid(title_link)
        assert (
            text
            == f"{self.name} marked <http://testserver/organizations/{self.organization.slug}/issues/{self.group.id}/?referrer=activity_notification&notification_uuid={notification_uuid}|{self.short_id}> as resolved"
        )
        assert (
            footer
            == f"{self.project.slug} | <http://testserver/settings/account/notifications/workflow/?referrer=resolved_activity-slack-user&notification_uuid={notification_uuid}&organizationId={self.organization.id}|Notification Settings>"
        )

        assert_any_analytics_event(
            record_analytics,
            EmailNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=self.group.id,
                notification_uuid=notification_uuid,
                category="",
                id=0,
                actor_type="User",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )
        assert_any_analytics_event(
            record_analytics,
            SlackIntegrationNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=self.group.id,
                notification_uuid=notification_uuid,
                actor_type="User",
                category="",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )

    @patch("sentry.analytics.record")
    def test_sends_deployment_notification(
        self, record_analytics: MagicMock, mock_post: MagicMock
    ) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when a release is deployed.
        """

        release = self.create_release()
        version_parsed = self.version_parsed = parse_release(release.version)["description"]
        with assume_test_silo_mode(SiloMode.CELL):
            url = (
                f"/api/0/organizations/{self.organization.slug}/releases/{release.version}/deploys/"
            )
            with self.tasks():
                response = self.client.post(
                    url, format="json", data={"environment": self.environment.name}
                )
            assert response.status_code == 201, response.content

        msg = mail.outbox[0]
        assert isinstance(msg, EmailMultiAlternatives)
        # check the txt version
        assert f"Version {version_parsed} was deployed to {self.environment.name} on" in msg.body
        # check the html version
        assert isinstance(msg.alternatives[0][0], str)
        assert (
            f"Version {version_parsed} was deployed to {self.environment.name}\n    </h2>\n"
            in msg.alternatives[0][0]
        )

        blocks = orjson.loads(mock_post.call_args.kwargs["blocks"])
        footer = blocks[1]["elements"][0]["text"]
        url = blocks[2]["elements"][0]["url"]
        text = mock_post.call_args.kwargs["text"]

        assert (
            text
            == f"Release {version_parsed} was deployed to {self.environment.name} for this project"
        )
        notification_uuid = get_notification_uuid(url)
        assert (
            f'href="http://testserver/organizations/{self.organization.slug}/releases/{release.version}/?project={self.project.id}&amp;referrer=release_activity&amp;notification_uuid={notification_uuid}"'
            in msg.alternatives[0][0]
        )
        assert url == (
            f"http://testserver/organizations/{self.organization.slug}/releases/{release.version}/?project={self.project.id}&unselectedSeries=Healthy&referrer=release_activity&notification_uuid={notification_uuid}"
        )
        assert (
            footer
            == f"{self.project.slug} | <http://testserver/settings/account/notifications/deploy/?referrer=release_activity-slack-user&notification_uuid={notification_uuid}|Notification Settings>"
        )
        assert_any_analytics_event(
            record_analytics,
            EmailNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=None,
                notification_uuid=notification_uuid,
                category="",
                id=0,
                actor_type="User",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )
        assert_any_analytics_event(
            record_analytics,
            SlackIntegrationNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=None,
                notification_uuid=notification_uuid,
                actor_type="User",
                category="",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )

    @patch("sentry.analytics.record")
    def test_sends_regression_notification(
        self, record_analytics: MagicMock, mock_post: MagicMock
    ) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when an issue regresses.
        """
        # resolve and unresolve the issue
        ts = time() - 300
        with assume_test_silo_mode(SiloMode.CELL):
            manager = EventManager(make_event(event_id="a" * 32, checksum="a" * 32, timestamp=ts))
            with self.tasks():
                event = manager.save(self.project.id)

            assert event.group_id is not None
            group = Group.objects.get(id=event.group_id)
            group.status = GroupStatus.RESOLVED
            group.substatus = None
            group.save()
            assert group.is_resolved()

            manager = EventManager(
                make_event(event_id="b" * 32, checksum="a" * 32, timestamp=ts + 50)
            )
            with self.tasks():
                event2 = manager.save(self.project.id)
            assert event.group_id == event2.group_id

            group = Group.objects.get(id=group.id)
            assert not group.is_resolved()

        msg = mail.outbox[0]
        assert isinstance(msg, EmailMultiAlternatives)
        # check the txt version
        assert f"Sentry marked {group.qualified_short_id} as a regression" in msg.body
        # check the html version
        assert isinstance(msg.alternatives[0][0], str)
        assert f"{group.qualified_short_id}</a> as a regression</p>" in msg.alternatives[0][0]

        blocks = orjson.loads(mock_post.call_args.kwargs["blocks"])
        block = blocks[1]["text"]["text"]
        footer = blocks[3]["elements"][0]["text"]
        text = mock_post.call_args.kwargs["text"]

        assert text == "Issue marked as regression"
        title_link = block[13:][1:-1]  # removes emoji and <>
        notification_uuid = get_notification_uuid(title_link)
        assert (
            footer
            == f"{self.project.slug} | <http://testserver/settings/account/notifications/workflow/?referrer=regression_activity-slack-user&notification_uuid={notification_uuid}&organizationId={self.organization.id}|Notification Settings>"
        )
        assert_any_analytics_event(
            record_analytics,
            EmailNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=group.id,
                notification_uuid=notification_uuid,
                category="",
                id=0,
                actor_type="User",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )
        assert_any_analytics_event(
            record_analytics,
            SlackIntegrationNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=group.id,
                notification_uuid=notification_uuid,
                actor_type="User",
                category="",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )

    def test_regression_enhanced_privacy_context(self, mock_post: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            self.organization.update(flags=F("flags").bitor(Organization.flags.enhanced_privacy))
            self.organization.refresh_from_db()

            activity = Activity.objects.create(
                project=self.project,
                group=self.group,
                type=ActivityType.SET_REGRESSION.value,
                user_id=self.user.id,
                data={"version": "1.0.0"},
            )
            notification = RegressionActivityNotification(activity)
            context = notification.get_context()
            assert context["enhanced_privacy"]

    def test_regression_enhanced_privacy_subject(self, mock_post: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            self.organization.update(flags=F("flags").bitor(Organization.flags.enhanced_privacy))
            self.organization.refresh_from_db()

            activity = Activity.objects.create(
                project=self.project,
                group=self.group,
                type=ActivityType.SET_REGRESSION.value,
                user_id=self.user.id,
                data={"version": "1.0.0"},
            )
            notification = RegressionActivityNotification(activity)
            subject = notification.get_subject()
            assert subject == self.group.qualified_short_id
            assert self.group.title not in subject

    def test_regression_enhanced_privacy_email(self, mock_post: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            self.organization.update(flags=F("flags").bitor(Organization.flags.enhanced_privacy))
            self.organization.refresh_from_db()

            activity = Activity.objects.create(
                project=self.project,
                group=self.group,
                type=ActivityType.SET_REGRESSION.value,
                user_id=self.user.id,
                data={"version": "1.0.0"},
            )
            notification = RegressionActivityNotification(activity)
            with self.tasks():
                notification.send()

            assert len(mail.outbox) >= 1
            msg = mail.outbox[0]
            assert isinstance(msg, EmailMultiAlternatives)

            assert self.group.title not in msg.body
            assert "regression" in msg.body
            assert "enhanced privacy" in msg.body

            html_content = msg.alternatives[0][0]
            assert isinstance(html_content, str)
            assert "enhanced privacy" in html_content

            assert self.group.title not in msg.subject
            qualified_short_id = self.group.qualified_short_id
            assert qualified_short_id is not None
            assert qualified_short_id in msg.subject

    @patch("sentry.analytics.record")
    def test_sends_resolved_in_release_notification(
        self, record_analytics: MagicMock, mock_post: MagicMock
    ) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when an issue is resolved by a release.
        """
        release = self.create_release()
        with assume_test_silo_mode(SiloMode.CELL):
            url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/"
            with self.tasks():
                response = self.client.put(
                    url,
                    format="json",
                    data={"status": "resolved", "statusDetails": {"inRelease": release.version}},
                )
            assert response.status_code == 200, response.content

        msg = mail.outbox[0]
        assert isinstance(msg, EmailMultiAlternatives)
        parsed_version = parse_release(release.version)["description"]
        # check the txt version
        assert (
            f"Resolved Issue\n\n{self.user.username} marked {self.short_id} as resolved in {parsed_version}"
            in msg.body
        )
        # check the html version
        assert isinstance(msg.alternatives[0][0], str)
        assert (
            f'text-decoration: none">{self.short_id}</a> as resolved in' in msg.alternatives[0][0]
        )

        blocks = orjson.loads(mock_post.call_args.kwargs["blocks"])
        block = blocks[1]["text"]["text"]
        footer = blocks[3]["elements"][0]["text"]
        text = mock_post.call_args.kwargs["text"]

        assert text == f"Issue marked as resolved in {parsed_version} by {self.name}"
        assert self.group.title in block
        title_link = block[13:][1:-1]  # removes emoji and <>
        notification_uuid = get_notification_uuid(title_link)
        assert (
            footer
            == f"{self.project.slug} | <http://testserver/settings/account/notifications/workflow/?referrer=resolved_in_release_activity-slack-user&notification_uuid={notification_uuid}&organizationId={self.organization.id}|Notification Settings>"
        )
        assert_any_analytics_event(
            record_analytics,
            EmailNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=self.group.id,
                notification_uuid=notification_uuid,
                category="",
                id=0,
                actor_type="User",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )
        assert_any_analytics_event(
            record_analytics,
            SlackIntegrationNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=self.group.id,
                notification_uuid=notification_uuid,
                actor_type="User",
                category="",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )

    def test_sends_processing_issue_notification(self, mock_post: MagicMock) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when an issue is held back for reprocessing
        """

    @patch("sentry.analytics.record")
    def test_sends_issue_notification(
        self, record_analytics: MagicMock, mock_post: MagicMock
    ) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when an issue comes in that triggers an alert rule.
        """

        with assume_test_silo_mode(SiloMode.CELL):
            trigger_group = self.create_data_condition_group(organization=self.organization)
            self.create_data_condition(
                condition_group=trigger_group,
                type=Condition.EVENT_SEEN_COUNT,
                comparison=1,
                condition_result=True,
            )
            workflow = self.create_workflow(
                organization=self.organization,
                name="a rule",
                when_condition_group=trigger_group,
            )
            detector = self.create_detector(
                project=self.project,
                type=ErrorGroupType.slug,
            )
            self.create_detector_workflow(detector=detector, workflow=workflow)
            action_group = self.create_data_condition_group(organization=self.organization)
            self.create_workflow_data_condition_group(
                workflow=workflow,
                condition_group=action_group,
            )
            action = self.create_action(
                type="email",
                config={
                    "target_type": ActionTarget.USER,
                    "target_display": None,
                    "target_identifier": str(self.user.id),
                },
            )
            self.create_data_condition_group_action(condition_group=action_group, action=action)
            min_ago = before_now(minutes=1).isoformat()
            event = self.store_event(
                data={
                    "message": "Hello world",
                    "timestamp": min_ago,
                },
                project_id=self.project.id,
            )
            with self.tasks():
                post_process_group(
                    is_new=True,
                    is_regression=False,
                    is_new_group_environment=True,
                    group_id=event.group_id,
                    event_id=event.event_id,
                    project_id=self.project.id,
                    eventstream_type=EventStreamEventType.Error.value,
                )

        msg = mail.outbox[0]
        assert isinstance(msg, EmailMultiAlternatives)
        # check the txt version
        assert "Details\n-------\n\n" in msg.body
        # check the html version
        assert isinstance(msg.alternatives[0][0], str)
        assert "Hello world</pre>" in msg.alternatives[0][0]

        blocks = orjson.loads(mock_post.call_args_list[0].kwargs["blocks"])
        block = blocks[1]["text"]["text"]
        footer = blocks[4]["elements"][0]["text"]

        assert "Hello world" in block
        title_link = block[13:][1:-1]  # removes emoji and <>
        notification_uuid = get_notification_uuid(title_link)
        assert (
            footer
            == f"{self.project.slug} | <http://testserver/settings/account/notifications/alerts/?referrer=issue_alert-slack-user&notification_uuid={notification_uuid}&organizationId={self.organization.id}|Notification Settings>"
        )
        assert_any_analytics_event(
            record_analytics,
            EmailNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=event.group_id,
                notification_uuid=notification_uuid,
                category="",
                id=0,
                actor_type="User",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )
        assert_any_analytics_event(
            record_analytics,
            SlackIntegrationNotificationSent(
                user_id=self.user.id,
                organization_id=self.organization.id,
                group_id=event.group_id,
                notification_uuid=notification_uuid,
                actor_type="User",
                category="",
            ),
            exclude_fields=["category", "id", "project_id", "actor_id", "actor_type"],
        )
