from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from django.db.models import QuerySet
from rest_framework.request import Request

from sentry import roles
from sentry.api.serializers.models.group import GroupStatusStr, get_group_status_label
from sentry.constants import ObjectStatus
from sentry.inbox.event_data import (
    InboxEventData,
    IssueAssignedDataResponse,
    IssueMentionedDataResponse,
    IssuePRReadyForReviewDataResponse,
)
from sentry.inbox.registry import inbox_item_event_type_registry, inbox_item_type_registry
from sentry.inbox.response_types import InboxIssueSubjectResponse
from sentry.inbox.types import InboxEventType, InboxItemType, InboxNotifier, InboxSubject
from sentry.models.activity import Activity, ActivityIntegration
from sentry.models.group import Group, GroupStatus
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.models.pullrequest import parse_pull_request_url
from sentry.models.team import TeamStatus
from sentry.notifications.models.notificationthread import NotificationThreadObjectType
from sentry.notifications.platform.templates.activity.base import build_activity_notification_data
from sentry.notifications.platform.threading import INBOX_GROUP_THREAD_KEY, ThreadKey
from sentry.notifications.platform.types import NotificationSource
from sentry.notifications.types import NotificationSettingEnum

if TYPE_CHECKING:
    from sentry.models.project import Project
    from sentry.notifications.platform.types import NotificationData, NotificationTarget


@dataclass(frozen=True, kw_only=True)
class IssueSubject(InboxSubject):
    short_id: str
    status: GroupStatusStr
    project_id: int
    project_slug: str

    def serialize(self) -> InboxIssueSubjectResponse:
        return {
            "id": str(self.id),
            "type": "issue",
            "title": self.title,
            "metadata": {
                "shortId": self.short_id,
                "status": self.status,
                "project": {"id": str(self.project_id), "slug": self.project_slug},
            },
        }


class IssueItemType(InboxItemType[Group]):
    subject_type = "issue"

    def get_subject_id(self, subject: Group) -> str:
        return str(subject.id)

    def get_organization_id(self, subject: Group) -> int:
        return subject.project.organization_id

    def get_project(self, subject: Group) -> Project:
        return subject.project

    def load_subject(self, *, organization: Organization, subject_id: str) -> Group | None:
        if not subject_id.isdecimal():
            return None
        # A group being deleted is as good as gone: its link would lead nowhere.
        return (
            Group.objects.select_related("project")
            .exclude(status__in=(GroupStatus.PENDING_DELETION, GroupStatus.DELETION_IN_PROGRESS))
            .get_or_none(id=int(subject_id), project__organization_id=organization.id)
        )

    def get_subjects(
        self, *, organization: Organization, subject_ids: Sequence[str]
    ) -> dict[str, IssueSubject]:
        ids = [int(subject_id) for subject_id in subject_ids if subject_id.isdecimal()]
        groups = Group.objects.filter(
            project__organization_id=organization.id, id__in=ids
        ).select_related("project")
        return {
            str(group.id): IssueSubject(
                id=group.id,
                title=group.title,
                short_id=group.qualified_short_id or "",
                status=get_group_status_label(group.status),
                project_id=group.project_id,
                project_slug=group.project.slug,
            )
            for group in groups
        }

    def get_visible_subjects(
        self, *, request: Request, organization: Organization
    ) -> QuerySet[Group]:
        issues = Group.objects.filter(
            project__organization=organization, project__status=ObjectStatus.ACTIVE
        ).exclude(
            status__in=(
                GroupStatus.PENDING_DELETION,
                GroupStatus.DELETION_IN_PROGRESS,
                GroupStatus.PENDING_MERGE,
            )
        )
        if not request.access.has_global_access:
            issues = issues.filter(project_id__in=request.access.accessible_project_ids)
        return issues

    def get_url(self, *, organization: Organization, subject_id: str) -> str:
        return organization.absolute_url(
            f"/organizations/{organization.slug}/inbox/issue/{subject_id}/"
        )

    def filter_recipients(self, *, subject: Group, user_ids: Sequence[int]) -> list[int]:
        """The given users with access to the issue's project, by the rules of
        ``OrganizationMemberAccess.has_project_access``."""
        project = subject.project
        if not user_ids or project.status != ObjectStatus.ACTIVE:
            return []
        members_by_user_id = {
            member.user_id: member
            for member in OrganizationMember.objects.filter(
                organization_id=project.organization_id, user_id__in=user_ids, user_is_active=True
            )
            if member.user_id is not None
        }
        if project.organization.flags.allow_joinleave:
            return list(members_by_user_id)
        team_member_ids = set(
            OrganizationMemberTeam.objects.filter(
                organizationmember__in=members_by_user_id.values(),
                is_active=True,
                team__status=TeamStatus.ACTIVE,
                team__projectteam__project=project,
            ).values_list("organizationmember_id", flat=True)
        )
        return [
            user_id
            for user_id, member in members_by_user_id.items()
            if roles.get(member.role).is_global or member.id in team_member_ids
        ]

    @classmethod
    def get_thread_key(cls, *, subject: Group) -> ThreadKey:
        return ThreadKey(
            key_type=NotificationSource.ISSUE,
            key_data={INBOX_GROUP_THREAD_KEY: subject.id},
            object_type=NotificationThreadObjectType.GROUP,
            object_id=subject.id,
        )


# Why Sentry assigned the issue, for assignments made automatically.
_AUTOMATIC_ASSIGNMENT_REASONS: dict[ActivityIntegration, str] = {
    ActivityIntegration.CODEOWNERS: "via Codeowners",
    ActivityIntegration.PROJECT_OWNERSHIP: "via ownership rules",
    ActivityIntegration.SUSPECT_COMMITTER: "via suspect commit",
    ActivityIntegration.SEER_SUGGESTED: "via Seer",
}


@dataclass(frozen=True, kw_only=True)
class IssueAssignedData(InboxEventData):
    assignment_source: ActivityIntegration | None
    activity_id: int

    def serialize(self) -> IssueAssignedDataResponse:
        return {"assignmentSource": self.assignment_source, "activityId": str(self.activity_id)}

    def get_url(self, subject_url: str) -> str:
        return urlsplit(subject_url)._replace(fragment=f"activity-{self.activity_id}").geturl()


@dataclass(frozen=True, kw_only=True)
class IssueAssignedEventType(InboxEventType[Group, IssueAssignedData]):
    def get_summary(self, *, data: IssueAssignedData, actor_name: str | None) -> str:
        summary = "Assigned to your team" if self.recipient == "team" else "Assigned to you"
        source = data.assignment_source
        if source is not None and (reason := _AUTOMATIC_ASSIGNMENT_REASONS.get(source)):
            return f"{summary} {reason}"
        if actor_name is None:
            return summary
        return f"{summary} by {actor_name}"


@dataclass(frozen=True, kw_only=True)
class IssueMentionedData(InboxEventData):
    comment_id: int  # ID of the note activity, exposed as commentId by the activity API.

    def serialize(self) -> IssueMentionedDataResponse:
        return {"commentId": str(self.comment_id)}

    def get_url(self, subject_url: str) -> str:
        return urlsplit(subject_url)._replace(fragment=f"activity-{self.comment_id}").geturl()


@dataclass(frozen=True, kw_only=True)
class IssueMentionedEventType(InboxEventType[Group, IssueMentionedData]):
    def get_summary(self, *, data: IssueMentionedData, actor_name: str | None) -> str:
        recipient = "your team" if self.recipient == "team" else "you"
        action = f"{actor_name} mentioned" if actor_name else "Mentioned"
        return f"{action} {recipient}"


@dataclass(frozen=True, kw_only=True)
class IssuePRReadyForReviewData(InboxEventData):
    activity_id: int
    pr_urls: list[str]
    seer_run_id: int  # Seer DbRunState ID.

    def serialize(self) -> IssuePRReadyForReviewDataResponse:
        return {
            "activityId": str(self.activity_id),
            "prUrls": self.pr_urls,
            "seerRunId": str(self.seer_run_id),
        }

    def get_url(self, subject_url: str) -> str:
        return urlsplit(subject_url)._replace(fragment=f"activity-{self.activity_id}").geturl()


@dataclass(frozen=True, kw_only=True)
class IssuePRReadyForReviewEventType(InboxEventType[Group, IssuePRReadyForReviewData]):
    def get_summary(self, *, data: IssuePRReadyForReviewData, actor_name: str | None) -> str:
        if len(data.pr_urls) > 1:
            return f"{len(data.pr_urls)} pull requests ready for review"
        if data.pr_urls and (pr := parse_pull_request_url(data.pr_urls[0])):
            return f"{pr.repo_full_name}#{pr.number} ready for review"
        return "Pull request ready for review"


@dataclass(frozen=True)
class IssueActivityNotifier[DataT: InboxEventData](InboxNotifier[Group, DataT]):
    """Sends the issue's activity notification for the Activity the event records."""

    get_activity_id: Callable[[DataT], int]

    def get_notification_data(
        self,
        *,
        subject: Group,
        data: DataT,
        url: str,
        target: NotificationTarget,
    ) -> NotificationData | None:
        activity = Activity.objects.get_or_none(id=self.get_activity_id(data), group=subject)
        if activity is None:
            return None
        return build_activity_notification_data(activity, target=target, inbox_url=url)


def _get_activity_id(data: IssueAssignedData | IssuePRReadyForReviewData) -> int:
    return data.activity_id


def _get_comment_activity_id(data: IssueMentionedData) -> int:
    return data.comment_id


ISSUE = IssueItemType()
inbox_item_type_registry.register(ISSUE.subject_type)(ISSUE)

ISSUE_USER_ASSIGNED = IssueAssignedEventType(
    event_type="issue.user_assigned",
    item_type=ISSUE,
    data_class=IssueAssignedData,
    notification_setting=NotificationSettingEnum.INBOX_ASSIGNMENTS,
    notifier=IssueActivityNotifier[IssueAssignedData](get_activity_id=_get_activity_id),
)
ISSUE_TEAM_ASSIGNED = IssueAssignedEventType(
    recipient="team",
    event_type="issue.team_assigned",
    item_type=ISSUE,
    data_class=IssueAssignedData,
    notification_setting=NotificationSettingEnum.INBOX_TEAM_ASSIGNMENTS,
    notifier=IssueActivityNotifier[IssueAssignedData](get_activity_id=_get_activity_id),
)
ISSUE_USER_MENTIONED = IssueMentionedEventType(
    event_type="issue.user_mentioned",
    item_type=ISSUE,
    data_class=IssueMentionedData,
    notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    notifier=IssueActivityNotifier[IssueMentionedData](get_activity_id=_get_comment_activity_id),
)
ISSUE_TEAM_MENTIONED = IssueMentionedEventType(
    recipient="team",
    event_type="issue.team_mentioned",
    item_type=ISSUE,
    data_class=IssueMentionedData,
    notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    notifier=IssueActivityNotifier[IssueMentionedData](get_activity_id=_get_comment_activity_id),
)
# Existing inbox rows use this type from before user and team deliveries were split.
ISSUE_PR_READY_FOR_REVIEW = IssuePRReadyForReviewEventType(
    event_type="issue.pr_ready_for_review",
    item_type=ISSUE,
    data_class=IssuePRReadyForReviewData,
    notification_setting=NotificationSettingEnum.INBOX_PULL_REQUESTS_READY,
    notifier=IssueActivityNotifier[IssuePRReadyForReviewData](get_activity_id=_get_activity_id),
)
ISSUE_USER_PR_READY_FOR_REVIEW = IssuePRReadyForReviewEventType(
    event_type="issue.user_pr_ready_for_review",
    item_type=ISSUE,
    data_class=IssuePRReadyForReviewData,
    notification_setting=NotificationSettingEnum.INBOX_PULL_REQUESTS_READY,
    notifier=IssueActivityNotifier[IssuePRReadyForReviewData](get_activity_id=_get_activity_id),
)
ISSUE_TEAM_PR_READY_FOR_REVIEW = IssuePRReadyForReviewEventType(
    recipient="team",
    event_type="issue.team_pr_ready_for_review",
    item_type=ISSUE,
    data_class=IssuePRReadyForReviewData,
    notification_setting=NotificationSettingEnum.INBOX_PULL_REQUESTS_READY,
    notifier=IssueActivityNotifier[IssuePRReadyForReviewData](get_activity_id=_get_activity_id),
)

inbox_item_event_type_registry.register(ISSUE_USER_ASSIGNED.event_type)(ISSUE_USER_ASSIGNED)
inbox_item_event_type_registry.register(ISSUE_TEAM_ASSIGNED.event_type)(ISSUE_TEAM_ASSIGNED)
inbox_item_event_type_registry.register(ISSUE_USER_MENTIONED.event_type)(ISSUE_USER_MENTIONED)
inbox_item_event_type_registry.register(ISSUE_TEAM_MENTIONED.event_type)(ISSUE_TEAM_MENTIONED)
inbox_item_event_type_registry.register(ISSUE_PR_READY_FOR_REVIEW.event_type)(
    ISSUE_PR_READY_FOR_REVIEW
)
inbox_item_event_type_registry.register(ISSUE_USER_PR_READY_FOR_REVIEW.event_type)(
    ISSUE_USER_PR_READY_FOR_REVIEW
)
inbox_item_event_type_registry.register(ISSUE_TEAM_PR_READY_FOR_REVIEW.event_type)(
    ISSUE_TEAM_PR_READY_FOR_REVIEW
)
