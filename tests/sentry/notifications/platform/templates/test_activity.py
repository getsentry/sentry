from typing import Any
from urllib.parse import urlencode

from sentry.notifications.platform.registry import template_registry
from sentry.notifications.platform.target import GenericNotificationTarget
from sentry.notifications.platform.templates.activity.assigned import get_assigned_subject
from sentry.notifications.platform.templates.activity.base import (
    ACTIVITY_NOTIFICATION_REFERRER,
    ACTIVITY_TYPE_TO_SOURCE,
    ENHANCED_PRIVACY_PUSH_BODY,
    EXAMPLE_ALERT_URL,
    EXAMPLE_ISSUE_URL,
    EXAMPLE_PROJECT_URL,
    EXAMPLE_USER_SETTINGS_URL,
    ActivityNotificationData,
    AssignedNotificationData,
    SetResolvedInReleaseNotificationData,
    build_activity_notification_data,
    build_footer,
    build_issue_link,
    build_subject_prefix,
    create_activity_notification_example,
    get_issue_description,
)
from sentry.notifications.platform.templates.activity.note import get_note_body
from sentry.notifications.platform.templates.activity.seer.base import (
    get_subject,
)
from sentry.notifications.platform.templates.activity.status_change.base import (
    get_status_change_subject,
)
from sentry.notifications.platform.types import (
    LinkTextBlock,
    MarkdownSection,
    NotificationProviderKey,
    NotificationSource,
    NotificationTargetResourceType,
    NotificationTextBlockType,
    PlainTextBlock,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.types.activity import ActivityType
from sentry.utils.http import absolute_uri


class ActivityAlertBaseTest(TestCase):
    def setUp(self) -> None:
        self.target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.EMAIL,
            resource_type=NotificationTargetResourceType.EMAIL,
            resource_id=str(self.user.id),
        )

    def test_all_seer_activity_types_mapped(self) -> None:
        seer_types = [
            ActivityType.SEER_RCA_STARTED,
            ActivityType.SEER_RCA_COMPLETED,
            ActivityType.SEER_SOLUTION_STARTED,
            ActivityType.SEER_SOLUTION_COMPLETED,
            ActivityType.SEER_CODING_STARTED,
            ActivityType.SEER_CODING_COMPLETED,
            ActivityType.SEER_PR_CREATED,
            ActivityType.SEER_PR_READY_FOR_REVIEW,
            ActivityType.SEER_ITERATION_STARTED,
            ActivityType.SEER_ITERATION_COMPLETED,
        ]
        for activity_type in seer_types:
            assert activity_type.value in ACTIVITY_TYPE_TO_SOURCE

    def test_all_resolved_activity_types_mapped(self) -> None:
        resolved_types = [
            ActivityType.SET_RESOLVED,
            ActivityType.SET_RESOLVED_IN_RELEASE,
            ActivityType.SET_RESOLVED_BY_AGE,
            ActivityType.SET_RESOLVED_IN_COMMIT,
        ]
        for activity_type in resolved_types:
            assert activity_type.value in ACTIVITY_TYPE_TO_SOURCE

    def test_build_footer(self) -> None:
        footer = build_footer(
            data=create_activity_notification_example(ActivityType.SEER_RCA_STARTED)
        )
        assert footer[0].type == NotificationTextBlockType.PLAIN_TEXT
        assert footer[0].text == "Project:"
        assert isinstance(footer[1], LinkTextBlock)
        assert footer[1].text == "javascript"
        assert footer[1].url == EXAMPLE_PROJECT_URL
        assert isinstance(footer[4], LinkTextBlock)
        assert footer[4].url == EXAMPLE_ALERT_URL
        assert isinstance(footer[6], LinkTextBlock)
        assert footer[6].text == "Manage Preferences"
        assert footer[6].url == EXAMPLE_USER_SETTINGS_URL

    def test_build_footer_no_alert(self) -> None:
        data = create_activity_notification_example(ActivityType.SEER_RCA_STARTED).copy(
            update={"alert_name": None, "alert_url": None}
        )
        footer = build_footer(data=data)
        assert not any(isinstance(b, LinkTextBlock) and b.url == EXAMPLE_ALERT_URL for b in footer)

    def test_build_issue_link(self) -> None:
        label = build_issue_link(issue_short_id="PROJ-1", issue_url=EXAMPLE_ISSUE_URL)
        assert label.type == NotificationTextBlockType.LINK
        assert label.text == "PROJ-1"

    def test_build_issue_link_no_short_id(self) -> None:
        label = build_issue_link(issue_short_id=None, issue_url=EXAMPLE_ISSUE_URL)
        assert label.text == "This issue"

    def test_get_issue_description(self) -> None:
        data = create_activity_notification_example(ActivityType.SEER_RCA_STARTED)
        sections = get_issue_description(data)
        assert len(sections) == 2
        blocks = sections[0].blocks
        assert blocks[0].type == NotificationTextBlockType.LINK
        assert any(
            b.type == NotificationTextBlockType.CODE and b.text == "/api/v1/users/list/"
            for b in blocks
        )
        assert (
            sections[1].blocks[0].text
            == "Cannot read properties of null (reading 'example_property')"
        )

    def test_get_issue_description_no_culprit(self) -> None:
        data = create_activity_notification_example(ActivityType.SEER_RCA_STARTED).copy(
            update={"issue_culprit": None}
        )
        sections = get_issue_description(data)
        blocks = sections[0].blocks
        assert not any(b.type == NotificationTextBlockType.CODE for b in blocks)

    def test_build_activity_notification_data(self) -> None:
        workflow = self.create_workflow(
            name="my_workflow",
            when_condition_group=self.create_data_condition_group(),
        )

        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SEER_RCA_STARTED.value,
        )
        data = build_activity_notification_data(
            activity=activity, target=self.target, workflow_id=workflow.id
        )

        assert isinstance(data, ActivityNotificationData)
        assert data.source == NotificationSource.ACTIVITY_SEER_RCA_STARTED
        assert data.activity_type == ActivityType.SEER_RCA_STARTED.value
        assert data.issue_short_id == self.group.qualified_short_id
        expected_issue_url = self.group.get_absolute_url(
            params={"seerDrawer": "true", "referrer": "activity_notification"}
        )
        assert absolute_uri(expected_issue_url) == data.issue_url
        assert data.issue_culprit == self.group.culprit
        assert data.project_url == self.organization.absolute_url(
            f"organizations/{self.organization.slug}/issues/",
            query=urlencode(
                {"project": self.project.id, "referrer": ACTIVITY_NOTIFICATION_REFERRER}
            ),
        )
        assert data.alert_url == self.organization.absolute_url(
            f"organizations/{self.organization.slug}/monitors/alerts/{workflow.id}/",
            query=urlencode({"referrer": ACTIVITY_NOTIFICATION_REFERRER}),
        )
        assert data.activity_data == activity.data
        assert data.user_settings_url == self.organization.absolute_url(
            "settings/account/notifications/alerts/",
            query=urlencode({"referrer": ACTIVITY_NOTIFICATION_REFERRER}),
        )
        assert data.email_headers is None
        assert data.email_subject_prefix == "[Sentry] "
        assert data.enhanced_privacy is False

    def test_build_activity_notification_data_enhanced_privacy(self) -> None:
        self.organization.flags.enhanced_privacy = True
        self.organization.save()
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SET_RESOLVED.value,
        )

        data = build_activity_notification_data(activity=activity, target=self.target)

        assert data.enhanced_privacy is True

    def test_build_subject_prefix(self) -> None:
        data = create_activity_notification_example(ActivityType.SET_RESOLVED)

        subject_prefix = build_subject_prefix(data)

        assert subject_prefix.type == NotificationTextBlockType.PLAIN_TEXT
        assert subject_prefix.text == "JAVASCRIPT-1 - ExampleError: something went wrong"

    def test_build_subject_prefix_enhanced_privacy(self) -> None:
        data = create_activity_notification_example(ActivityType.SET_RESOLVED).copy(
            update={"enhanced_privacy": True}
        )

        subject_prefix = build_subject_prefix(data)

        assert subject_prefix.type == NotificationTextBlockType.PLAIN_TEXT
        assert subject_prefix.text == "JAVASCRIPT-1"

    def test_build_activity_notification_data_user_settings_url_to_alerts(self) -> None:
        workflow = self.create_workflow(
            name="my_workflow",
            when_condition_group=self.create_data_condition_group(),
        )
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SEER_RCA_STARTED.value,
        )
        data = build_activity_notification_data(
            activity=activity, target=self.target, workflow_id=workflow.id
        )

        assert data.user_settings_url is not None
        assert "notifications/alerts/" in data.user_settings_url
        assert f"referrer={ACTIVITY_NOTIFICATION_REFERRER}" in data.user_settings_url

    def test_build_activity_notification_data_user_settings_url_to_workflow(self) -> None:
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SEER_RCA_STARTED.value,
        )
        data = build_activity_notification_data(activity=activity, target=self.target)

        assert data.user_settings_url is not None
        assert "notifications/workflow/" in data.user_settings_url
        assert f"referrer={ACTIVITY_NOTIFICATION_REFERRER}" in data.user_settings_url

    def test_build_activity_notification_data_user_settings_url_dm(self) -> None:
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SEER_RCA_STARTED.value,
        )
        target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_type=NotificationTargetResourceType.DIRECT_MESSAGE,
            resource_id="U12345",
        )
        data = build_activity_notification_data(activity=activity, target=target)

        assert data.user_settings_url is not None
        assert "notifications/workflow/" in data.user_settings_url
        assert f"referrer={ACTIVITY_NOTIFICATION_REFERRER}" in data.user_settings_url

    def test_build_activity_notification_data_user_settings_url_channel_excluded(self) -> None:
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SEER_RCA_STARTED.value,
        )
        target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_type=NotificationTargetResourceType.CHANNEL,
            resource_id="C12345",
        )
        data = build_activity_notification_data(activity=activity, target=target)

        assert data.user_settings_url is None

    @with_feature("organizations:issue-inbox")
    def test_build_activity_notification_data_seer_activity_inbox_url(self) -> None:
        activity = self.create_group_activity(
            group=self.group, type=ActivityType.SEER_RCA_STARTED.value
        )
        data = build_activity_notification_data(activity=activity, target=self.target)

        expected_inbox_url = self.organization.absolute_url(
            f"organizations/{self.organization.slug}/issues/inbox/",
            query=urlencode(
                {
                    "project": self.project.id,
                    "preview": self.group.id,
                    "referrer": "activity_notification",
                }
            ),
        )
        assert absolute_uri(expected_inbox_url) == data.issue_url

    @with_feature("organizations:issue-inbox")
    def test_build_activity_notification_data_non_seer_activity_uses_issue_url(self) -> None:
        activity = self.create_group_activity(
            group=self.group, type=ActivityType.SET_RESOLVED.value
        )
        data = build_activity_notification_data(activity=activity, target=self.target)

        expected_issue_url = self.group.get_absolute_url(
            params={"referrer": ACTIVITY_NOTIFICATION_REFERRER}
        )
        assert absolute_uri(expected_issue_url) == data.issue_url

    def test_build_activity_notification_data_sentry_app_user_name(self) -> None:
        sentry_app = self.create_internal_integration(name="Linear", organization=self.organization)
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SET_RESOLVED.value,
            user_id=sentry_app.proxy_user_id,
        )
        data = build_activity_notification_data(activity=activity, target=self.target)

        assert data.activity_user_name == "Linear"

    def test_build_activity_notification_data_release_url_has_referrer(self) -> None:
        activity = self.create_group_activity(
            group=self.group,
            type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
            data={"version": "1.2.3"},
        )
        data = build_activity_notification_data(activity=activity, target=self.target)

        assert isinstance(data, SetResolvedInReleaseNotificationData)
        assert data.release_url == self.organization.absolute_url(
            f"organizations/{self.organization.slug}/releases/1.2.3/",
            query=urlencode(
                {"project": self.project.id, "referrer": ACTIVITY_NOTIFICATION_REFERRER}
            ),
        )


class ActivitySeerAlertBaseTest(TestCase):
    def test_get_subject_with_qualified_short_id(self) -> None:
        data = create_activity_notification_example(ActivityType.SEER_RCA_STARTED)
        subject = get_subject("Root Cause Analysis Started", data)
        assert len(subject) == 2
        assert subject[0].text == "Root Cause Analysis Started for"
        assert subject[1].type == NotificationTextBlockType.CODE
        assert subject[1].text == "JAVASCRIPT-1"

    def test_get_subject_without_qualified_short_id(self) -> None:
        data = create_activity_notification_example(ActivityType.SEER_RCA_STARTED).copy(
            update={"issue_short_id": None}
        )
        subject = get_subject("Root Cause Analysis Started", data)
        assert len(subject) == 1
        assert "a Sentry Issue" in subject[0].text


class ActivitySetResolvedAlertBaseTest(TestCase):
    def test_get_status_change_subject_with_short_id(self) -> None:
        data = create_activity_notification_example(ActivityType.SET_RESOLVED)
        subject = get_status_change_subject(data)
        assert subject[0].type == NotificationTextBlockType.PLAIN_TEXT
        assert subject[0].text == "JAVASCRIPT-1 - ExampleError: something went wrong"
        assert "was resolved" in subject[1].text

    def test_get_status_change_subject_without_short_id(self) -> None:
        data = create_activity_notification_example(ActivityType.SET_RESOLVED).copy(
            update={"issue_short_id": None, "activity_user_name": None}
        )
        subject = get_status_change_subject(data)
        assert len(subject) == 2
        assert subject[0].text == "An Issue"
        assert subject[1].text == "was resolved"

    def test_get_status_change_subject_with_user(self) -> None:
        data = create_activity_notification_example(ActivityType.SET_RESOLVED)
        subject = get_status_change_subject(data)
        assert any(
            "by Jane Doe" in b.text
            for b in subject
            if b.type == NotificationTextBlockType.PLAIN_TEXT
        )


class ActivityAssignedAlertBaseTest(TestCase):
    def test_automated_assignment_subject(self) -> None:
        """Test that automated Sentry App assignments show 'auto-assigned' without proxy email"""
        data_dict = create_activity_notification_example(
            ActivityType.ASSIGNED,
            activity_data={
                "assignee": "123",
                "assigneeEmail": "user@example.com",
                "assigneeType": "user",
            },
        ).dict()

        # Simulate Sentry App automated assignment
        data_dict.update(
            {
                "activity_user_name": "sentry-0-issue-assigner-abc123-uuid@proxy-user.sentry.io",
                "is_automated": True,
            }
        )

        data = AssignedNotificationData(
            **data_dict,
            assignee_label="the workflows team",
            assignee_url=None,
        )

        subject = get_assigned_subject(data)
        subject_text = " ".join(b.text for b in subject)

        # Should say "auto-assigned" not show proxy email
        assert "auto-assigned" in subject_text
        assert "proxy-user.sentry.io" not in subject_text
        assert "the workflows team" in subject_text


class NoteActivityTemplateTest(TestCase):
    def test_comment_is_quoted_markdown(self) -> None:
        text = "**@Jane Doe** take a look\n\n- one\n- two"
        data = create_activity_notification_example(ActivityType.NOTE, activity_data={"text": text})

        assert get_note_body(data) == [
            MarkdownSection(
                blocks=[PlainTextBlock(text="> **@Jane Doe** take a look\n>\n> - one\n> - two")]
            )
        ]


class ActivityPushTest(TestCase):
    def _render(self, source: NotificationSource, **overrides: Any) -> tuple[str, str]:
        template_cls = template_registry.get(source)
        data = template_cls.example_data
        push = template_cls().render(data.copy(update=overrides)).push
        assert push is not None
        assert push.url == data.issue_url
        return push.title, push.body

    def test_text(self) -> None:
        assert self._render(NotificationSource.ACTIVITY_NOTE) == (
            "Jane Doe commented on JAVASCRIPT-1",
            "@Jane Doe this looks like it might be related to the `auth` migration.",
        )
        assert self._render(NotificationSource.ACTIVITY_ASSIGNED) == (
            "JAVASCRIPT-1 assigned to Jane Doe",
            "ExampleError: something went wrong",
        )
        assert self._render(NotificationSource.ACTIVITY_SEER_PR_READY_FOR_REVIEW) == (
            "Pull request ready for JAVASCRIPT-1",
            "ExampleError: something went wrong",
        )

    def test_without_optional_data(self) -> None:
        assert self._render(
            NotificationSource.ACTIVITY_NOTE,
            activity_user_name=None,
            issue_short_id=None,
            activity_data=None,
        ) == ("New comment on an issue", "")

    def test_enhanced_privacy_hides_details(self) -> None:
        for source in (
            NotificationSource.ACTIVITY_NOTE,
            NotificationSource.ACTIVITY_ASSIGNED,
            NotificationSource.ACTIVITY_SEER_PR_READY_FOR_REVIEW,
        ):
            with self.subTest(source=str(source)):
                title, body = self._render(source, enhanced_privacy=True)

                assert "JAVASCRIPT-1" in title
                assert "ExampleError" not in title
                assert body == ENHANCED_PRIVACY_PUSH_BODY
