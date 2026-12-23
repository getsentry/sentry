import logging
from typing import Any
from urllib.parse import urlencode

import meteorjson as orjson
from django.conf import settings
from django.core.mail.message import make_msgid

from sentry import features
from sentry.models.activity import Activity
from sentry.models.commit import Commit
from sentry.models.group import Group
from sentry.models.groupemailthread import GroupEmailThread
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.team import Team
from sentry.notifications.platform.types import (
    CodeSection,
    CodeTextBlock,
    LinkTextBlock,
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedPush,
    NotificationSection,
    NotificationSource,
    NotificationTarget,
    NotificationTargetResourceType,
    NotificationTextBlock,
    ParagraphSection,
    PlainTextBlock,
)
from sentry.sentry_apps.services.app import app_service
from sentry.types.activity import SEER_ACTIVITY_TYPES, ActivityType
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.service import user_service
from sentry.utils import metrics
from sentry.utils.email import group_id_to_email
from sentry.utils.email.address import get_from_email_domain
from sentry.utils.http import absolute_uri
from sentry.utils.strings import is_valid_dot_atom
from sentry.utils.urls import add_params_to_url
from sentry.workflow_engine.models import Workflow

logger = logging.getLogger(__name__)

ACTIVITY_TYPE_TO_SOURCE: dict[int, NotificationSource] = {
    ActivityType.SEER_RCA_STARTED.value: NotificationSource.ACTIVITY_SEER_RCA_STARTED,
    ActivityType.SEER_RCA_COMPLETED.value: NotificationSource.ACTIVITY_SEER_RCA_COMPLETED,
    ActivityType.SEER_SOLUTION_STARTED.value: NotificationSource.ACTIVITY_SEER_SOLUTION_STARTED,
    ActivityType.SEER_SOLUTION_COMPLETED.value: NotificationSource.ACTIVITY_SEER_SOLUTION_COMPLETED,
    ActivityType.SEER_CODING_STARTED.value: NotificationSource.ACTIVITY_SEER_CODING_STARTED,
    ActivityType.SEER_CODING_COMPLETED.value: NotificationSource.ACTIVITY_SEER_CODING_COMPLETED,
    ActivityType.SEER_PR_CREATED.value: NotificationSource.ACTIVITY_SEER_PR_CREATED,
    ActivityType.SEER_PR_READY_FOR_REVIEW.value: NotificationSource.ACTIVITY_SEER_PR_READY_FOR_REVIEW,
    ActivityType.SEER_ITERATION_STARTED.value: NotificationSource.ACTIVITY_SEER_ITERATION_STARTED,
    ActivityType.SEER_ITERATION_COMPLETED.value: NotificationSource.ACTIVITY_SEER_ITERATION_COMPLETED,
    ActivityType.SET_RESOLVED.value: NotificationSource.ACTIVITY_SET_RESOLVED,
    ActivityType.SET_RESOLVED_IN_RELEASE.value: NotificationSource.ACTIVITY_SET_RESOLVED_IN_RELEASE,
    ActivityType.SET_RESOLVED_BY_AGE.value: NotificationSource.ACTIVITY_SET_RESOLVED_BY_AGE,
    ActivityType.SET_RESOLVED_IN_COMMIT.value: NotificationSource.ACTIVITY_SET_RESOLVED_IN_COMMIT,
    ActivityType.SET_REGRESSION.value: NotificationSource.ACTIVITY_SET_REGRESSION,
    ActivityType.SET_ESCALATING.value: NotificationSource.ACTIVITY_SET_ESCALATING,
    ActivityType.SET_IGNORED.value: NotificationSource.ACTIVITY_SET_IGNORED,
    ActivityType.SET_UNRESOLVED.value: NotificationSource.ACTIVITY_SET_UNRESOLVED,
    ActivityType.NOTE.value: NotificationSource.ACTIVITY_NOTE,
    ActivityType.ASSIGNED.value: NotificationSource.ACTIVITY_ASSIGNED,
    ActivityType.UNASSIGNED.value: NotificationSource.ACTIVITY_UNASSIGNED,
}

ACTIVITY_TYPE_TO_LEGACY_EMAIL_CATEGORY: dict[int, str] = {
    ActivityType.SET_RESOLVED.value: "resolved_activity",
    ActivityType.SET_REGRESSION.value: "regression_activity",
    ActivityType.NOTE.value: "note_activity",
    ActivityType.ASSIGNED.value: "assigned_activity",
    ActivityType.UNASSIGNED.value: "unassigned_activity",
    ActivityType.SET_RESOLVED_IN_RELEASE.value: "resolved_in_release_activity",
    ActivityType.SET_ESCALATING.value: "escalating_activity",
}

ACTIVITY_NOTIFICATION_REFERRER = "activity_notification"
EXAMPLE_PROJECT_URL = "https://sentry.io/organizations/acme/issues/?project=123"
EXAMPLE_ISSUE_URL = "https://sentry.io/organizations/acme/issues/1/"
EXAMPLE_ALERT_URL = "https://sentry.io/organizations/acme/monitors/alerts/1/"
EXAMPLE_USER_SETTINGS_URL = "https://sentry.io/settings/account/notifications/alerts/"
FOOTER_DELIMITER = " · "
ENHANCED_PRIVACY_PUSH_BODY = "Details are hidden because your organization uses enhanced privacy."


class ActivityNotificationData(NotificationData):
    source: NotificationSource
    activity_type: int
    activity_data: dict[str, Any] | None = None
    # The name of the user who is associated with an activity (Activity.user_id)
    activity_user_name: str | None = None
    issue_short_id: str | None = None
    issue_url: str
    issue_title: str
    issue_culprit: str | None = None
    issue_description: str | None = None
    project_slug: str
    project_url: str
    # If this notification was triggered by an alert (Workflow)...
    alert_name: str | None = None
    alert_url: str | None = None
    # If the target recipient is a user, this link will direct them to their notification preferences.
    user_settings_url: str | None = None
    email_headers: dict[str, str] | None = None
    email_subject_prefix: str | None = None
    email_subject: str | None = None
    enhanced_privacy: bool = False


def create_activity_notification_example(
    activity_type: ActivityType,
    activity_data: dict[str, Any] | None = None,
) -> ActivityNotificationData:
    return ActivityNotificationData(
        organization_id=1,
        activity_user_name="Jane Doe",
        issue_short_id="JAVASCRIPT-1",
        issue_url=EXAMPLE_ISSUE_URL,
        issue_title="ExampleError: something went wrong",
        issue_description="Cannot read properties of null (reading 'example_property')",
        issue_culprit="/api/v1/users/list/",
        project_slug="javascript",
        project_url=EXAMPLE_PROJECT_URL,
        alert_name="Notify #feed-issues via Slack",
        alert_url=EXAMPLE_ALERT_URL,
        source=ACTIVITY_TYPE_TO_SOURCE[activity_type.value],
        activity_type=activity_type.value,
        activity_data=activity_data,
        user_settings_url=EXAMPLE_USER_SETTINGS_URL,
    )


class SetResolvedInCommitNotificationData(ActivityNotificationData):
    commit_sha: str | None = None
    commit_message: str | None = None


class SetResolvedInReleaseNotificationData(ActivityNotificationData):
    release_url: str | None = None


class AssignedNotificationData(ActivityNotificationData):
    assignee_label: str
    assignee_url: str | None = None
    is_automated: bool = False


def get_activity_user_name(user: RpcUser, organization_id: int) -> str | None:
    if not user.is_sentry_app:
        return user.get_display_name()
    # A Sentry App acts through a proxy user whose display name is a long generated
    # email, so name the app instead.
    installation = app_service.find_installation_by_proxy_user(
        proxy_user_id=user.id, organization_id=organization_id
    )
    return installation.sentry_app.name if installation else None


def build_subject_prefix(data: ActivityNotificationData) -> NotificationTextBlock:
    return PlainTextBlock(
        text=_get_issue_label(
            issue_short_id=data.issue_short_id,
            issue_title=data.issue_title,
            enhanced_privacy=data.enhanced_privacy,
        )
    )


def _get_issue_label(
    *, issue_short_id: str | None, issue_title: str, enhanced_privacy: bool
) -> str:
    if issue_title and issue_short_id and not enhanced_privacy:
        return f"{issue_short_id} - {issue_title}"
    elif issue_short_id:
        return issue_short_id
    else:
        return "An Issue"


def build_footer(data: ActivityNotificationData) -> list[NotificationTextBlock]:
    blocks: list[NotificationTextBlock] = [
        PlainTextBlock(text="Project:"),
        LinkTextBlock(text=data.project_slug, url=data.project_url),
    ]
    if data.alert_name and data.alert_url:
        blocks.append(PlainTextBlock(text=FOOTER_DELIMITER))
        blocks.append(PlainTextBlock(text="Alert:"))
        blocks.append(LinkTextBlock(text=data.alert_name, url=data.alert_url))
    if data.user_settings_url:
        blocks.append(PlainTextBlock(text=FOOTER_DELIMITER))
        blocks.append(LinkTextBlock(text="Manage Preferences", url=data.user_settings_url))
    return blocks


def build_issue_link(issue_short_id: str | None, issue_url: str) -> LinkTextBlock:
    label = issue_short_id or "This issue"
    return LinkTextBlock(text=label, url=issue_url)


def build_push(
    data: ActivityNotificationData, *, title: str, body: str
) -> NotificationRenderedPush:
    """The title is shown even with enhanced privacy, so it must not contain issue details."""
    return NotificationRenderedPush(
        title=title,
        body=ENHANCED_PRIVACY_PUSH_BODY if data.enhanced_privacy else body,
        url=data.issue_url,
    )


def get_issue_description(data: ActivityNotificationData) -> list[NotificationSection]:
    blocks: list[NotificationTextBlock] = [LinkTextBlock(text=data.issue_title, url=data.issue_url)]
    if data.issue_culprit:
        blocks.extend([PlainTextBlock(text="—"), CodeTextBlock(text=data.issue_culprit)])
    sections: list[NotificationSection] = [ParagraphSection(blocks=blocks)]
    if data.issue_description:
        sections.append(CodeSection(blocks=[PlainTextBlock(text=data.issue_description)]))
    return sections


def extract_notification_models_by_activity(
    activity: Activity,
) -> tuple[Group, Project, Organization]:
    try:
        group = Group.objects.get_from_cache(id=activity.group_id)
    except Group.DoesNotExist:
        raise ValueError(f"Group not found: {activity.group_id}")
    try:
        project = Project.objects.get_from_cache(id=activity.project_id)
    except Project.DoesNotExist:
        raise ValueError(f"Project not found: {activity.project_id}")
    try:
        organization = Organization.objects.get_from_cache(id=project.organization_id)
    except Organization.DoesNotExist:
        raise ValueError(f"Organization not found: {project.organization_id}")

    return group, project, organization


def build_activity_email_headers(
    *,
    activity_type: int,
    group: Group,
    project: Project,
    organization: Organization,
    target: NotificationTarget,
    use_group_email_thread: bool,
) -> dict[str, str] | None:
    legacy_category = ACTIVITY_TYPE_TO_LEGACY_EMAIL_CATEGORY.get(activity_type)
    if legacy_category is None or target.provider_key != NotificationProviderKey.EMAIL:
        return None

    message_id = make_msgid(domain=get_from_email_domain())
    headers = {
        "X-SMTPAPI": orjson.dumps({"category": legacy_category}).decode(),
        "X-Sentry-Project": project.slug,
        "X-Sentry-Logger": group.logger,
        "X-Sentry-Logger-Level": group.get_level_display(),
        "X-Sentry-Reply-To": group_id_to_email(group.id, organization.id),
        "Message-Id": message_id,
    }
    list_id_label = f"{project.slug}.{organization.slug}"
    if is_valid_dot_atom(list_id_label):
        headers["List-Id"] = f"<{list_id_label}.{settings.SENTRY_MAIL_LIST_NAMESPACE}>"

    if not use_group_email_thread:
        return headers

    email = target.resource_id
    if GroupEmailThread.can_track_email(email):
        thread, created = GroupEmailThread.objects.get_or_create(
            email=email,
            group=group,
            defaults={"project": project, "msgid": message_id},
        )
        if not created:
            headers["In-Reply-To"] = thread.msgid
            headers["References"] = thread.msgid
    else:
        # Email is too long for GroupEmailThread.email; send without threading.
        metrics.incr(
            "mail.group_email_thread.skipped_long_email",
            tags={"source": "activity_platform"},
            sample_rate=1.0,
        )
        logger.warning(
            "mail.group_email_thread.skipped_long_email",
            extra={"group_id": group.id, "email_length": len(email)},
        )
    return headers


def get_assignee_str(activity: Activity, organization: Organization) -> str:
    """Get a human-readable version of the assignment's target."""

    assignee_id = activity.data.get("assignee") if activity.data else None
    assignee_email: str | None = activity.data.get("assigneeEmail") if activity.data else None

    if activity.data and activity.data.get("assigneeType") == "team":
        assignee_team = (
            Team.objects.get_or_none(id=assignee_id, organization=organization)
            if assignee_id is not None
            else None
        )
        if assignee_team:
            return f"the {assignee_team.slug} team"
        return "an unknown team"

    if str(activity.user_id) == str(assignee_id):
        return "themselves"

    assignee_user = user_service.get_user(user_id=assignee_id) if assignee_id is not None else None
    if assignee_user:
        assignee: str = assignee_user.get_display_name()
        return assignee
    if assignee_email:
        return assignee_email
    return "an unknown user"


def build_activity_notification_data(
    activity: Activity,
    *,
    target: NotificationTarget,
    workflow_id: int | None = None,
    inbox_url: str | None = None,
) -> ActivityNotificationData:
    """
    With an inbox URL, the notification links to the event in the inbox and to inbox
    notification settings instead of to the issue and workflow notification settings.
    """
    from sentry.integrations.messaging.message_builder import (
        build_attachment_text,
        build_attachment_title,
    )
    from sentry.mail.notifications import build_subject_prefix

    source = ACTIVITY_TYPE_TO_SOURCE.get(activity.type)
    if source is None:
        raise ValueError(f"No notification source for activity type: {activity.type}")

    group, project, organization = extract_notification_models_by_activity(activity)

    email_headers = build_activity_email_headers(
        activity_type=activity.type,
        group=group,
        project=project,
        organization=organization,
        target=target,
        # Inbox emails thread with each other through the notification platform instead.
        use_group_email_thread=inbox_url is None,
    )
    email_subject_prefix = (
        f"{build_subject_prefix(project).rstrip()} "
        if target.provider_key == NotificationProviderKey.EMAIL
        else None
    )

    workflow: Workflow | None = None
    if workflow_id:
        try:
            workflow = Workflow.objects.get(id=workflow_id, organization_id=organization.id)
        except Workflow.DoesNotExist:
            raise ValueError(f"Workflow not found: {workflow_id}")

    issue_url = group.get_absolute_url(params={"referrer": ACTIVITY_NOTIFICATION_REFERRER})
    if ActivityType(activity.type) in SEER_ACTIVITY_TYPES:
        issue_url = group.get_absolute_url(
            params={"seerDrawer": "true", "referrer": ACTIVITY_NOTIFICATION_REFERRER}
        )
        if features.has("organizations:issue-inbox", organization):
            issue_url = organization.absolute_url(
                f"organizations/{organization.slug}/issues/inbox/",
                query=urlencode(
                    {
                        "project": project.id,
                        "preview": group.id,
                        "referrer": ACTIVITY_NOTIFICATION_REFERRER,
                    }
                ),
            )
    if inbox_url is not None:
        issue_url = add_params_to_url(inbox_url, {"referrer": ACTIVITY_NOTIFICATION_REFERRER})

    issue_title = build_attachment_title(group) or ""
    enhanced_privacy = bool(organization.flags.enhanced_privacy)
    # Every inbox email about an issue gets the same subject, because mail clients such as Gmail
    # only thread emails whose subjects match.
    email_subject = (
        _get_issue_label(
            issue_short_id=group.qualified_short_id,
            issue_title=issue_title,
            enhanced_privacy=enhanced_privacy,
        )
        if inbox_url is not None and target.provider_key == NotificationProviderKey.EMAIL
        else None
    )

    action_data = dict(
        source=source,
        organization_id=organization.id,
        activity_type=activity.type,
        issue_short_id=group.qualified_short_id,
        issue_url=absolute_uri(issue_url),
        issue_title=issue_title,
        enhanced_privacy=enhanced_privacy,
        issue_culprit=group.culprit,
        issue_description=build_attachment_text(group),
        project_slug=project.slug,
        project_url=organization.absolute_url(
            f"organizations/{organization.slug}/issues/",
            query=urlencode({"project": project.id, "referrer": ACTIVITY_NOTIFICATION_REFERRER}),
        ),
        activity_data=activity.data,
        activity_user_name=None,
        email_headers=email_headers,
        email_subject_prefix=email_subject_prefix,
        email_subject=email_subject,
    )

    if workflow:
        action_data.update(
            {
                "alert_name": workflow.name,
                "alert_url": organization.absolute_url(
                    f"organizations/{organization.slug}/monitors/alerts/{workflow_id}/",
                    query=urlencode({"referrer": ACTIVITY_NOTIFICATION_REFERRER}),
                ),
            }
        )

    if target.resource_type in {
        NotificationTargetResourceType.DIRECT_MESSAGE,
        NotificationTargetResourceType.EMAIL,
    }:
        # Note: This is NOT backwards, a Workflow model comes from the workflow engine, powering alerts
        # The category of 'workflow' refers to subscribers to issues, which don't come from alerts.
        notification_category = "inbox" if inbox_url else ("alerts" if workflow else "workflow")
        action_data.update(
            {
                "user_settings_url": organization.absolute_url(
                    f"settings/account/notifications/{notification_category}/",
                    query=urlencode({"referrer": ACTIVITY_NOTIFICATION_REFERRER}),
                )
            }
        )

    user = user_service.get_user(user_id=activity.user_id) if activity.user_id else None
    if user:
        action_data["activity_user_name"] = get_activity_user_name(
            user=user, organization_id=organization.id
        )

    match activity.type:
        case ActivityType.SET_RESOLVED_IN_COMMIT.value:
            commit_sha = None
            commit_message = None
            if activity.data and "commit" in activity.data:
                try:
                    commit = Commit.objects.get(id=activity.data["commit"])
                    commit_sha = commit.short_id
                    commit_message = commit.message
                except Commit.DoesNotExist:
                    pass
            return SetResolvedInCommitNotificationData(
                **action_data, commit_sha=commit_sha, commit_message=commit_message
            )
        case ActivityType.SET_RESOLVED_IN_RELEASE.value:
            release_url = None
            # If version is missing, None or "" -> it was resolved in an upcoming release
            if activity.data and activity.data.get("version"):
                raw_version = activity.data["version"]
                release_url = organization.absolute_url(
                    f"organizations/{organization.slug}/releases/{raw_version}/",
                    query=urlencode(
                        {"project": project.id, "referrer": ACTIVITY_NOTIFICATION_REFERRER}
                    ),
                )
            return SetResolvedInReleaseNotificationData(**action_data, release_url=release_url)

        case ActivityType.ASSIGNED.value:
            assignee_label = get_assignee_str(activity=activity, organization=organization)
            assignee_email = activity.data.get("assigneeEmail") if activity.data else None
            assignee_url = None
            # TODO(Leander): If a team is assigned, maybe link to the team page?
            if assignee_email:
                assignee_url = f"mailto:{assignee_email}"

            return AssignedNotificationData(
                **action_data,
                assignee_label=assignee_label,
                assignee_url=assignee_url,
                is_automated=bool(user and user.is_sentry_app),
            )
        case _:
            return ActivityNotificationData(**action_data)
