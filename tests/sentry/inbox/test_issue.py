from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from django.db import IntegrityError, router, transaction

from sentry.auth.access import from_member
from sentry.inbox.event_data import InboxEventData
from sentry.inbox.issue import (
    ISSUE,
    ISSUE_USER_ASSIGNED,
    IssueAssignedData,
    IssueMentionedData,
    IssuePRReadyForReviewData,
    IssueSubject,
)
from sentry.inbox.registry import inbox_item_event_type_registry, inbox_item_type_registry
from sentry.inbox.types import InboxActor
from sentry.issues.comments import create_comment, update_comment
from sentry.models.activity import Activity, ActivityIntegration
from sentry.models.group import Group, GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.grouphistory import GroupHistory, GroupHistoryStatus
from sentry.models.groupowner import GroupOwnerType
from sentry.models.organizationmember import OrganizationMember
from sentry.notifications.models.inboxitem import InboxItem
from sentry.notifications.models.inboxitemevent import InboxActorType, InboxItemEvent
from sentry.notifications.platform.inbox import create_inbox_items
from sentry.notifications.types import NotificationSettingEnum
from sentry.seer.entrypoints.operator import record_seer_activity
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.types.activity import ActivityType
from sentry.workflow_engine.defaults.workflows import ensure_inbox_workflow
from sentry.workflow_engine.models import Action, Detector
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.tasks.actions import trigger_action
from sentry.workflow_engine.tasks.workflows import process_workflow_activity
from sentry.workflow_engine.types import UnsupportedActionEvent, WorkflowEventData


class IssueItemTypeTest(TestCase):
    def test_identity(self) -> None:
        group = self.create_group(project=self.project)

        assert inbox_item_type_registry.get("issue") is ISSUE
        assert ISSUE.get_subject_id(group) == str(group.id)
        assert ISSUE.get_organization_id(group) == self.organization.id

    def test_subjects(self) -> None:
        project = self.create_project(slug="test-project")
        first = self.create_group(
            project=project, short_id=1, data={"title": "First issue"}, status=GroupStatus.IGNORED
        )
        other = self.create_group(
            project=self.create_project(organization=self.create_organization()),
            data={"title": "Other organization"},
        )
        deleted = self.create_group(project=self.project)
        deleted_id = str(deleted.id)
        deleted.delete()

        with self.assertNumQueries(1):
            subjects = ISSUE.get_subjects(
                organization=self.organization,
                subject_ids=[str(first.id), str(other.id), deleted_id, "invalid"],
            )

        assert subjects == {
            str(first.id): IssueSubject(
                id=first.id,
                title="First issue",
                short_id="TEST-PROJECT-1",
                status="ignored",
                project_id=project.id,
                project_slug="test-project",
            ),
        }

    def test_subject_serialize(self) -> None:
        subject = IssueSubject(
            id=1,
            title="First issue",
            short_id="WEB-1",
            status="resolved",
            project_id=2,
            project_slug="web",
        )

        assert subject.serialize() == {
            "id": "1",
            "type": "issue",
            "title": "First issue",
            "metadata": {
                "shortId": "WEB-1",
                "status": "resolved",
                "project": {"id": "2", "slug": "web"},
            },
        }

    def test_url(self) -> None:
        organization = self.organization
        expected = organization.absolute_url(f"/organizations/{organization.slug}/inbox/issue/123/")

        with self.assertNumQueries(0):
            assert ISSUE.get_url(organization=organization, subject_id="123") == expected

    def test_filter_recipients_matches_project_access(self) -> None:
        team_member = self.create_user()
        self.create_member(organization=self.organization, user=team_member, teams=[self.team])
        manager = self.create_user()
        self.create_member(organization=self.organization, user=manager, role="manager")
        outsider = self.create_user()
        self.create_member(organization=self.organization, user=outsider)
        other_team_member = self.create_user()
        self.create_member(
            organization=self.organization,
            user=other_team_member,
            teams=[self.create_team(organization=self.organization)],
        )
        users = [team_member, manager, outsider, other_team_member]
        group = self.create_group(project=self.project)

        for open_membership in (False, True):
            self.organization.flags.allow_joinleave = open_membership
            self.organization.save()
            group = Group.objects.get(id=group.id)
            with self.subTest(open_membership=open_membership):
                expected = {
                    user.id
                    for user in users
                    if from_member(
                        OrganizationMember.objects.get(
                            organization=self.organization, user_id=user.id
                        )
                    ).has_project_access(group.project)
                }
                assert (
                    set(
                        ISSUE.filter_recipients(subject=group, user_ids=[user.id for user in users])
                    )
                    == expected
                )
                assert expected == (
                    {user.id for user in users} if open_membership else {team_member.id, manager.id}
                )

    def test_event_urls_link_to_activity(self) -> None:
        subject_url = ISSUE.get_url(organization=self.organization, subject_id="123")

        for data in (
            IssueAssignedData(assignment_source=None, activity_id=456),
            IssueMentionedData(comment_id=456),
            IssuePRReadyForReviewData(activity_id=456, pr_urls=[], seer_run_id=1),
        ):
            assert data.get_url(subject_url) == f"{subject_url}#activity-456"


@pytest.mark.parametrize(
    "event_type, data_class",
    [
        ("issue.user_assigned", IssueAssignedData),
        ("issue.team_assigned", IssueAssignedData),
        ("issue.user_mentioned", IssueMentionedData),
        ("issue.team_mentioned", IssueMentionedData),
        ("issue.user_pr_ready_for_review", IssuePRReadyForReviewData),
        ("issue.team_pr_ready_for_review", IssuePRReadyForReviewData),
    ],
)
def test_event_types(event_type: str, data_class: type[InboxEventData]) -> None:
    event = inbox_item_event_type_registry.get(event_type)

    assert event.item_type is ISSUE
    assert event.data_class is data_class


@with_feature(
    {
        "organizations:universal-inbox-recording": True,
        "organizations:universal-inbox": False,
        "organizations:workflow-engine-activity-workflows": False,
    }
)
class IssueProducerRecordingTest(TestCase):
    @patch.object(process_workflow_activity, "delay")
    def test_assignment_ignores_delivery_preferences_and_unchanged_assignments(
        self, delay: Mock
    ) -> None:
        assignee = self.create_user()
        self.create_member(organization=self.organization, user=assignee, teams=[self.team])
        for provider in ("email", "slack"):
            self.create_notification_settings_provider(
                user_id=assignee.id,
                scope_type="user",
                scope_identifier=assignee.id,
                provider=provider,
                type=NotificationSettingEnum.WORKFLOW.value,
                value="never",
            )

        GroupAssignee.objects.assign(self.group, assignee, acting_user=self.user)
        GroupAssignee.objects.assign(self.group, assignee, acting_user=self.user)

        delay.assert_not_called()
        event = InboxItemEvent.objects.get()
        assert event.type == "issue.user_assigned"
        assert event.inbox_item.user_id == assignee.id
        assert event.inbox_item.organization_id == self.organization.id
        assert event.inbox_item.subject_id == str(self.group.id)
        activity = Activity.objects.get(group=self.group, type=ActivityType.ASSIGNED.value)
        assert event.data == {
            "activity_id": activity.id,
            "assignment_source": None,
        }
        assert event.actor_type == InboxActorType.USER
        assert event.actor_id == self.user.id
        assert (
            Activity.objects.filter(group=self.group, type=ActivityType.ASSIGNED.value).count() == 1
        )

    def test_self_assignment(self) -> None:
        GroupAssignee.objects.assign(self.group, self.user, acting_user=self.user)

        assert GroupAssignee.objects.get(group=self.group).user_id == self.user.id
        assert not InboxItem.objects.exists()

    def test_team_assignment(self) -> None:
        teammate = self.create_user()
        self.create_member(organization=self.organization, user=teammate, teams=[self.team])

        GroupAssignee.objects.assign(self.group, self.team, acting_user=self.user)

        event = InboxItemEvent.objects.get()
        assert event.type == "issue.team_assigned"
        assert event.inbox_item.user_id == teammate.id
        activity = Activity.objects.get(group=self.group, type=ActivityType.ASSIGNED.value)
        assert event.data == {
            "activity_id": activity.id,
            "assignment_source": None,
        }

    def test_reassignment_records_a_new_event(self) -> None:
        assignee = self.create_user()
        self.create_member(organization=self.organization, user=assignee)
        GroupAssignee.objects.assign(self.group, assignee, acting_user=self.user)
        GroupAssignee.objects.deassign(self.group, acting_user=self.user)
        GroupAssignee.objects.assign(self.group, assignee, acting_user=self.user)

        events = list(InboxItemEvent.objects.order_by("id"))
        activities = list(
            Activity.objects.filter(group=self.group, type=ActivityType.ASSIGNED.value).order_by(
                "id"
            )
        )
        assert len(events) == 2
        assert [event.data["activity_id"] for event in events] == [
            activity.id for activity in activities
        ]

    def test_replaying_assignment_does_not_record_another_event(self) -> None:
        assignee = self.create_user()
        self.create_member(organization=self.organization, user=assignee)
        GroupAssignee.objects.assign(self.group, assignee, acting_user=self.user)
        activity = Activity.objects.get(group=self.group, type=ActivityType.ASSIGNED.value)

        create_inbox_items(
            event_type=ISSUE_USER_ASSIGNED,
            subject=self.group,
            data=IssueAssignedData(activity_id=activity.id, assignment_source=None),
            user_ids=[assignee.id],
            actor=InboxActor.user(self.user.id),
        )

        assert InboxItemEvent.objects.count() == 1

    def test_assignment_integrations(self) -> None:
        for integration in ActivityIntegration:
            group = self.create_group(project=self.project)
            with self.subTest(integration=integration):
                GroupAssignee.objects.assign(
                    group, self.user, extra={"integration": integration.value}
                )

                event = InboxItemEvent.objects.get(inbox_item__subject_id=str(group.id))
                assert event.data["assignment_source"] == integration.value
                assert event.actor_type == InboxActorType.SYSTEM
                assert event.actor_id is None

    def test_unknown_integration_does_not_interrupt_assignment(self) -> None:
        result = GroupAssignee.objects.assign(
            self.group, self.user, extra={"integration": "unknown"}
        )

        assert result["new_assignment"] is True
        assert GroupAssignee.objects.get(group=self.group).user_id == self.user.id
        assert Activity.objects.filter(group=self.group, type=ActivityType.ASSIGNED.value).exists()
        assert GroupHistory.objects.filter(
            group=self.group, status=GroupHistoryStatus.ASSIGNED
        ).exists()
        assert not InboxItem.objects.exists()

    @patch.object(process_workflow_activity, "delay")
    def test_comment_records_user_and_team_mentions_separately(self, delay: Mock) -> None:
        mentioned = self.create_user()
        self.create_member(organization=self.organization, user=mentioned, teams=[self.team])
        subscriber = self.create_user()
        self.create_member(organization=self.organization, user=subscriber)
        self.create_group_subscription(group=self.group, user_id=subscriber.id)

        note = create_comment(
            group=self.group,
            user=self.user,
            data={
                "text": "Please take a look",
                "mentions": [
                    {"id": mentioned.id, "actor_type": "User"},
                    {"id": mentioned.id, "actor_type": "User"},
                    {"id": self.user.id, "actor_type": "User"},
                    {"id": self.team.id, "actor_type": "Team"},
                    {"id": self.team.id, "actor_type": "Team"},
                ],
            },
            source="web",
        )

        assert note is not None
        delay.assert_not_called()
        event = InboxItemEvent.objects.get(type="issue.user_mentioned")
        assert event.inbox_item.user_id == mentioned.id
        assert event.data == {"comment_id": note.id}
        assert event.actor_id == self.user.id
        team_event = InboxItemEvent.objects.get(type="issue.team_mentioned")
        assert team_event.inbox_item_id == event.inbox_item_id
        assert team_event.data == {
            "comment_id": note.id,
        }
        assert team_event.actor_id == self.user.id

        duplicate = create_comment(
            group=self.group, user=self.user, data=dict(note.data), source="web"
        )
        assert duplicate is None
        assert InboxItemEvent.objects.count() == 2

    def test_comment_without_mentions_and_comment_edits(self) -> None:
        mentioned = self.create_user()
        self.create_member(organization=self.organization, user=mentioned, teams=[self.team])
        note = create_comment(
            group=self.group, user=self.user, data={"text": "A comment"}, source="web"
        )
        assert note is not None
        update_comment(
            note,
            user=self.user,
            data={"text": "An edit", "mentions": [{"id": mentioned.id, "actor_type": "User"}]},
            source="web",
        )

        assert not InboxItem.objects.exists()

    def test_comment_with_only_team_mentions(self) -> None:
        teammate = self.create_user()
        self.create_member(organization=self.organization, user=teammate, teams=[self.team])

        note = create_comment(
            group=self.group,
            user=self.user,
            data={
                "text": "Please take a look",
                "mentions": [{"id": self.team.id, "actor_type": "Team"}],
            },
            source="web",
        )

        assert note is not None
        event = InboxItemEvent.objects.get()
        assert event.type == "issue.team_mentioned"
        assert event.inbox_item.user_id == teammate.id
        assert event.data["comment_id"] == note.id

    def test_mentions_exclude_other_orgs_and_inactive_members(self) -> None:
        foreign_user = self.create_user()
        foreign_org = self.create_organization()
        foreign_team = self.create_team(organization=foreign_org)
        self.create_member(organization=foreign_org, user=foreign_user, teams=[foreign_team])
        inactive = self.create_user(is_active=False)
        self.create_member(organization=self.organization, user=inactive, user_is_active=False)
        former_teammate = self.create_user()
        self.create_member(organization=self.organization, user=former_teammate, teams=[self.team])
        self.team.organizationmemberteam_set.filter(
            organizationmember__user_id=former_teammate.id
        ).update(is_active=False)

        create_comment(
            group=self.group,
            user=self.user,
            data={
                "text": "A mention",
                "mentions": [
                    {"id": foreign_user.id, "actor_type": "User"},
                    {"id": foreign_team.id, "actor_type": "Team"},
                    {"id": inactive.id, "actor_type": "User"},
                    {"id": self.team.id, "actor_type": "Team"},
                ],
            },
            source="web",
        )

        assert not InboxItem.objects.exists()

    def test_pr_ready_prefers_assignee_to_suggested_owner(self) -> None:
        suggested = self.create_user()
        self.create_member(organization=self.organization, user=suggested)
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.SEER_SUGGESTED.value, user_id=suggested.id
        )
        GroupAssignee.objects.assign(self.group, self.user, acting_user=self.user)
        for provider in ("email", "slack"):
            self.create_notification_settings_provider(
                user_id=self.user.id,
                scope_type="user",
                scope_identifier=self.user.id,
                provider=provider,
                type=NotificationSettingEnum.ISSUE_ALERTS.value,
                value="never",
            )

        with self.options({"issues.record-seer-actions-as-activities": True}):
            record_seer_activity(
                group=self.group,
                event_type=SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
                event_payload={
                    "run_id": 123,
                    "pull_requests": [
                        {"pull_request": {"pr_url": "https://github.com/example/repo/pull/1"}}
                    ],
                },
            )

        event = InboxItemEvent.objects.get()
        assert event.inbox_item.user_id == self.user.id
        assert event.type == "issue.user_pr_ready_for_review"
        assert event.data == {
            "activity_id": Activity.objects.get(
                group=self.group, type=ActivityType.SEER_PR_READY_FOR_REVIEW.value
            ).id,
            "pr_urls": ["https://github.com/example/repo/pull/1"],
            "seer_run_id": 123,
        }
        assert event.actor_type == InboxActorType.SYSTEM
        assert event.actor_id is None

    def test_pr_ready_falls_back_to_owners_and_expands_teams(self) -> None:
        teammate = self.create_user()
        self.create_member(organization=self.organization, user=teammate, teams=[self.team])
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.SEER_SUGGESTED.value, user_id=self.user.id
        )
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.CODEOWNERS.value, team=self.team
        )

        with self.options({"issues.record-seer-actions-as-activities": True}):
            record_seer_activity(
                group=self.group,
                event_type=SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
                event_payload={
                    "run_id": 123,
                    "pull_requests": [
                        {"pull_request": {"pr_url": "https://github.com/example/repo/pull/1"}},
                        {"pull_request": {"pr_url": "https://github.com/example/repo/pull/2"}},
                    ],
                },
            )

        pr_urls = [
            "https://github.com/example/repo/pull/1",
            "https://github.com/example/repo/pull/2",
        ]
        events = InboxItemEvent.objects.values_list("inbox_item__user_id", "type", "data__pr_urls")
        assert sorted(events) == sorted(
            [
                (self.user.id, "issue.user_pr_ready_for_review", pr_urls),
                (teammate.id, "issue.team_pr_ready_for_review", pr_urls),
            ]
        )

    def test_pr_ready_for_team_assignee(self) -> None:
        GroupAssignee.objects.assign(self.group, self.team)
        with self.options({"issues.record-seer-actions-as-activities": True}):
            record_seer_activity(
                group=self.group,
                event_type=SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
                event_payload={
                    "run_id": 123,
                    "pull_requests": [
                        {"pull_request": {"pr_url": "https://github.com/example/repo/pull/1"}}
                    ],
                },
            )

        assert set(
            InboxItemEvent.objects.filter(inbox_item__user_id=self.user.id).values_list(
                "type", flat=True
            )
        ) == {"issue.team_assigned", "issue.team_pr_ready_for_review"}

    def test_pr_ready_records_each_run(self) -> None:
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.SEER_SUGGESTED.value, user_id=self.user.id
        )
        with self.options({"issues.record-seer-actions-as-activities": True}):
            for run_id in (123, 456):
                record_seer_activity(
                    group=self.group,
                    event_type=SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
                    event_payload={
                        "run_id": run_id,
                        "pull_requests": [
                            {"pull_request": {"pr_url": "https://github.com/example/repo/pull/1"}}
                        ],
                    },
                )

        item = InboxItem.objects.get()
        assert sorted(item.events.values_list("data__seer_run_id", flat=True)) == [123, 456]

    def test_pr_ready_skips_missing_pull_request_urls(self) -> None:
        self.create_group_owner(
            group=self.group, type=GroupOwnerType.SEER_SUGGESTED.value, user_id=self.user.id
        )

        with (
            self.options({"issues.record-seer-actions-as-activities": True}),
            patch(
                "sentry.seer.entrypoints.operator.Activity.objects.create_group_activity",
                return_value=Activity(id=456, type=ActivityType.SEER_PR_READY_FOR_REVIEW.value),
            ),
        ):
            record_seer_activity(
                group=self.group,
                event_type=SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
                event_payload={
                    "run_id": 123,
                    "pull_requests": [
                        {},
                        {"pull_request": None},
                        {"pull_request": {}},
                        {"pull_request": {"pr_url": None}},
                        {"pull_request": {"pr_url": ""}},
                        {"pull_request": {"pr_url": "https://github.com/example/repo/pull/1"}},
                    ],
                },
            )

        event = InboxItemEvent.objects.get()
        assert event.data["pr_urls"] == ["https://github.com/example/repo/pull/1"]

    def test_pr_ready_without_pull_request_list(self) -> None:
        with (
            self.options({"issues.record-seer-actions-as-activities": True}),
            patch("sentry.seer.entrypoints.operator.logger.exception") as log_exception,
        ):
            for payload in (
                {"run_id": 123},
                {"run_id": 123, "pull_requests": None},
            ):
                with self.subTest(payload=payload):
                    record_seer_activity(
                        group=self.group,
                        event_type=SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
                        event_payload=payload,
                    )

        log_exception.assert_not_called()
        assert not InboxItemEvent.objects.exists()

    def test_recording_disabled_preserves_assignment_and_comments(self) -> None:
        mentioned = self.create_user()
        self.create_member(organization=self.organization, user=mentioned)
        with self.feature({"organizations:universal-inbox-recording": False}):
            GroupAssignee.objects.assign(self.group, self.user)
            note = create_comment(
                group=self.group,
                user=self.user,
                data={
                    "text": "A mention",
                    "mentions": [{"id": mentioned.id, "actor_type": "User"}],
                },
                source="web",
            )

        assert GroupAssignee.objects.get(group=self.group).user_id == self.user.id
        assert note is not None
        assert not InboxItem.objects.exists()

    def test_rollback_does_not_record_a_comment(self) -> None:
        group, user = self.group, self.user
        mentioned = self.create_user()
        self.create_member(organization=self.organization, user=mentioned, teams=[self.team])
        with pytest.raises(RuntimeError, match="rollback"):
            with transaction.atomic(using=router.db_for_write(Activity)):
                create_comment(
                    group=group,
                    user=user,
                    data={
                        "text": "A mention",
                        "mentions": [{"id": mentioned.id, "actor_type": "User"}],
                    },
                    source="web",
                )
                assert InboxItemEvent.objects.count() == 1
                raise RuntimeError("rollback")

        assert not Activity.objects.filter(group=group, type=ActivityType.NOTE.value).exists()
        assert not InboxItem.objects.exists()

    def test_recording_failure_does_not_fail_assignment(self) -> None:
        with (
            patch(
                "sentry.inbox.issue.InboxEventType.record", side_effect=RuntimeError("write failed")
            ),
            self.assertLogs("sentry.safe.function", level="ERROR") as logs,
        ):
            GroupAssignee.objects.assign(self.group, self.user)

        assert [record.getMessage() for record in logs.records] == [
            "create_inbox_items.process_error"
        ]
        assert GroupAssignee.objects.get(group=self.group).user_id == self.user.id
        assert Activity.objects.filter(group=self.group, type=ActivityType.ASSIGNED.value).exists()

    def test_recording_failure_does_not_roll_back_comment(self) -> None:
        mentioned = self.create_user()
        self.create_member(organization=self.organization, user=mentioned)

        with patch(
            "sentry.inbox.types.InboxItemEvent.objects.bulk_create",
            side_effect=IntegrityError("write failed"),
        ):
            note = create_comment(
                group=self.group,
                user=self.user,
                data={
                    "text": "A mention",
                    "mentions": [{"id": mentioned.id, "actor_type": "User"}],
                },
                source="web",
            )

        assert note is not None
        assert Activity.objects.filter(id=note.id).exists()
        assert not InboxItem.objects.exists()


@with_feature("organizations:workflow-engine-activity-workflows")
class IssueActivityWorkflowTest(TestCase):
    def setUp(self) -> None:
        self.group = self.create_group(project=self.project)
        detector = Detector.get_issue_stream_detector_for_project(self.group.project_id)
        triggers = self.create_data_condition_group()
        self.create_data_condition(
            condition_group=triggers,
            type=Condition.EVERY_EVENT,
            comparison=True,
            condition_result=True,
        )
        self.alert = self.create_workflow(when_condition_group=triggers)
        self.create_detector_workflow(detector=detector, workflow=self.alert)
        actions = self.create_data_condition_group()
        self.create_workflow_data_condition_group(workflow=self.alert, condition_group=actions)
        self.create_data_condition_group_action(condition_group=actions)
        self.recipient = self.create_user()
        self.create_member(organization=self.organization, user=self.recipient, teams=[self.team])
        ensure_inbox_workflow(self.organization)

    def group_without_detectors(self) -> Group:
        return self.create_group(project=self.create_project(create_default_detectors=False))

    def run_committed_activity(self, delay: Mock, activity: Activity) -> None:
        delay.assert_called_once_with(
            activity_id=activity.id, group_id=activity.group_id, detector_id=None
        )
        assert not InboxItemEvent.objects.exists()
        with (
            self.feature("organizations:universal-inbox-recording"),
            self.tasks(),
            patch.object(
                trigger_action, "apply_async", wraps=trigger_action.apply_async
            ) as enqueue,
        ):
            process_workflow_activity(**delay.call_args.kwargs)
        assert self.alert.id not in {
            call.kwargs["kwargs"]["workflow_id"] for call in enqueue.call_args_list
        }

    def test_team_assignment_enqueues_after_commit(self) -> None:
        with patch.object(process_workflow_activity, "delay") as delay:
            with transaction.atomic(using=router.db_for_write(Activity)):
                GroupAssignee.objects.assign(self.group, self.team, acting_user=self.user)
                delay.assert_not_called()
        activity = Activity.objects.get(group=self.group, type=ActivityType.ASSIGNED.value)
        self.run_committed_activity(delay, activity)
        event = InboxItemEvent.objects.get(type="issue.team_assigned")
        assert event.inbox_item.user_id == self.recipient.id
        assert event.data["activity_id"] == activity.id

    def test_mixed_mentions_enqueue_one_activity(self) -> None:
        with patch.object(process_workflow_activity, "delay") as delay:
            note = create_comment(
                group=self.group,
                user=self.user,
                source="web",
                data={
                    "text": "Please take a look",
                    "mentions": [
                        {"id": self.recipient.id, "actor_type": "User"},
                        {"id": self.team.id, "actor_type": "Team"},
                    ],
                },
            )
        assert note is not None
        self.run_committed_activity(delay, note)
        events = InboxItemEvent.objects.filter(
            data__comment_id=note.id, inbox_item__subject_id=str(self.group.id)
        )
        assert list(events.order_by("type").values_list("type", flat=True)) == [
            "issue.team_mentioned",
            "issue.user_mentioned",
        ]

    def test_removed_mentions_do_not_fire_issue_alert(self) -> None:
        with patch.object(process_workflow_activity, "delay") as delay:
            note = create_comment(
                group=self.group,
                user=self.user,
                source="web",
                data={
                    "text": "Review",
                    "mentions": [{"id": self.recipient.id, "actor_type": "User"}],
                },
            )
            assert note is not None
            update_comment(note, user=self.user, source="web", data={"mentions": []})
        self.run_committed_activity(delay, note)

    def test_assignment_without_a_detector_records_inbox_event(self) -> None:
        group = self.group_without_detectors()
        with patch.object(process_workflow_activity, "delay") as delay:
            GroupAssignee.objects.assign(group, self.recipient, acting_user=self.user)
        activity = Activity.objects.get(group=group, type=ActivityType.ASSIGNED.value)
        self.run_committed_activity(delay, activity)
        assert (
            InboxItemEvent.objects.get(type="issue.user_assigned").inbox_item.user_id
            == self.recipient.id
        )

    def test_rollback_and_plain_notes_do_not_enqueue(self) -> None:
        with patch.object(process_workflow_activity, "delay") as delay:
            create_comment(
                group=self.group, user=self.user, source="web", data={"text": "No mentions"}
            )
            with transaction.atomic(using=router.db_for_write(Activity)):
                GroupAssignee.objects.assign(self.group, self.recipient, acting_user=self.user)
                transaction.set_rollback(True, using=router.db_for_write(Activity))
            delay.assert_not_called()

    def test_seer_and_resolution_do_not_match_the_default(self) -> None:
        group = self.group_without_detectors()
        for kind in (ActivityType.SEER_PR_READY_FOR_REVIEW, ActivityType.SET_RESOLVED):
            with (
                self.assertNoLogs("sentry.workflow_engine", level="ERROR"),
                patch.object(process_workflow_activity, "delay") as delay,
                patch.object(trigger_action, "apply_async") as enqueue,
            ):
                activity = Activity.objects.create_group_activity(
                    group, type=kind, send_notification=False
                )
                delay.assert_called_once_with(
                    activity_id=activity.id, group_id=group.id, detector_id=None
                )
                process_workflow_activity(**delay.call_args.kwargs)
                enqueue.assert_not_called()


@with_feature("organizations:universal-inbox-recording")
class AddToInboxActionTest(TestCase):
    def test_replaying_mention_activity_records_each_type_once(self) -> None:
        recipient = self.create_user()
        self.create_member(organization=self.organization, user=recipient, teams=[self.team])
        note = Activity.objects.create_without_group_action(
            type=ActivityType.NOTE.value,
            group=self.group,
            project=self.project,
            user_id=self.user.id,
            data={
                "mentions": [
                    {"actor_type": "User", "id": recipient.id},
                    {"actor_type": "Team", "id": self.team.id},
                    {"actor_type": "User", "id": "invalid"},
                ]
            },
        )
        event = WorkflowEventData(event=note, group=self.group)
        action = self.create_action(type=Action.Type.ADD_TO_INBOX)
        with patch(
            "sentry.workflow_engine.processors.detector.get_preferred_detector",
            return_value=self.create_detector(project=self.project),
        ):
            for _ in range(2):
                action.trigger(event, notification_uuid=str(uuid4()), workflow_id=1)

        assert list(
            InboxItemEvent.objects.order_by("type").values_list(
                "type", "inbox_item__user_id", "inbox_item__subject_id", "actor_id", "data"
            )
        ) == [
            (kind, recipient.id, str(self.group.id), self.user.id, {"comment_id": note.id})
            for kind in ("issue.team_mentioned", "issue.user_mentioned")
        ]

    def test_excludes_unsupported_activities_and_mismatched_groups(self) -> None:
        action = self.create_action(type=Action.Type.ADD_TO_INBOX)
        validate = action.get_handler().validate_event_data
        note = Activity(
            id=1, type=ActivityType.NOTE.value, group=self.group, project=self.project, data={}
        )
        with pytest.raises(UnsupportedActionEvent):
            validate(WorkflowEventData(event=note, group=self.group))

        note.type = ActivityType.ASSIGNED.value
        note.data = {"assigneeType": "user", "assignee": str(self.user.id)}
        validate(WorkflowEventData(event=note, group=self.group))
        with pytest.raises(UnsupportedActionEvent):
            validate(WorkflowEventData(event=note, group=self.create_group(project=self.project)))
