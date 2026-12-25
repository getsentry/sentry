from collections.abc import Iterable, Sequence
from functools import partial

from django.db import router, transaction
from django.db.models import Q

from sentry import features
from sentry.inbox.event_data import InboxEventData
from sentry.inbox.issue import (
    ISSUE,
    ISSUE_TEAM_PR_READY_FOR_REVIEW,
    ISSUE_USER_PR_READY_FOR_REVIEW,
    IssuePRReadyForReviewData,
)
from sentry.inbox.registry import inbox_item_event_type_registry
from sentry.inbox.types import InboxActor, InboxEventType
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.notifications.models.inboxitemevent import InboxItemEvent
from sentry.notifications.platform.strategies.issue_owners import IssueOwnersActivityAlertStrategy
from sentry.notifications.platform.threading import ThreadingOptions
from sentry.notifications.platform.types import NotificationProviderKey
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import notifications_tasks
from sentry.types.activity import ActivityType
from sentry.types.actor import ActorType
from sentry.utils.safe import safe_execute

_INBOX_NOTIFIED_ACTIVITY_TYPES = frozenset(
    {
        ActivityType.ASSIGNED.value,
        ActivityType.NOTE.value,
        ActivityType.SEER_PR_READY_FOR_REVIEW.value,
    }
)


def create_inbox_items[SubjectT, DataT: InboxEventData](
    *,
    event_type: InboxEventType[SubjectT, DataT],
    subject: SubjectT,
    data: DataT,
    user_ids: Iterable[int] = (),
    team_ids: Iterable[int] = (),
    actor: InboxActor,
) -> None:
    """
    Records one inbox event for each user and each active member of each team. Recipients outside
    the subject's organization or not allowed to see the subject are dropped, and a user reached
    more than once gets one event. Each user with a new event is then notified per their setting
    for the event type.
    """
    organization = Organization.objects.get_from_cache(
        id=event_type.item_type.get_organization_id(subject)
    )
    if not features.has("organizations:universal-inbox-recording", organization):
        return

    recipient_user_ids = event_type.item_type.filter_recipients(
        subject=subject,
        user_ids=_get_recipient_user_ids(
            organization_id=organization.id, user_ids=user_ids, team_ids=team_ids
        ),
    )
    events = event_type.record(
        subject=subject, data=data, recipient_user_ids=recipient_user_ids, actor=actor
    )
    if (
        events
        and event_type.notifier is not None
        and features.has("organizations:universal-inbox-notifications", organization)
    ):
        # Building a notification can look things up slowly, such as rendering a chart, so it
        # runs in a task rather than in the request or task that recorded the events. Failing to
        # queue it must not fail the recording, which callers such as the Inbox action retry.
        transaction.on_commit(
            partial(
                safe_execute,
                send_inbox_notifications.delay,
                organization_id=organization.id,
                event_type=event_type.event_type,
                event_ids=[event.id for event in events],
            ),
            using=router.db_for_write(InboxItemEvent),
        )


@instrumented_task(
    name="sentry.notifications.platform.inbox.send_inbox_notifications",
    namespace=notifications_tasks,
    processing_deadline_duration=30,
    silo_mode=SiloMode.CELL,
)
def send_inbox_notifications(
    *, organization_id: int, event_type: str, event_ids: list[int]
) -> None:
    """
    Notifies the recipients of new inbox events, all of one type and about one subject, per
    their settings. Events whose subject is gone since, or whose recipient is no longer allowed
    to see it, are dropped.
    """
    inbox_event_type = inbox_item_event_type_registry.get(event_type)
    events = list(
        InboxItemEvent.objects.filter(
            id__in=event_ids, inbox_item__organization_id=organization_id
        ).select_related("inbox_item")
    )
    if not events:
        return
    organization = Organization.objects.get_from_cache(id=organization_id)
    subject = inbox_event_type.item_type.load_subject(
        organization=organization, subject_id=events[0].inbox_item.subject_id
    )
    if subject is None:
        return
    # A recipient may have lost access to the subject, such as by leaving its project's team,
    # since the events were recorded.
    allowed_user_ids = set(
        inbox_event_type.item_type.filter_recipients(
            subject=subject, user_ids=[event.inbox_item.user_id for event in events]
        )
    )
    events = [event for event in events if event.inbox_item.user_id in allowed_user_ids]
    if not events:
        return
    _send_notifications(
        organization=organization,
        event_type=inbox_event_type,
        subject=subject,
        data=inbox_event_type.data_class.from_payload(events[0].data),
        events=events,
    )


def create_pr_ready_inbox_items(
    *, group: Group, data: IssuePRReadyForReviewData, actor: InboxActor
) -> None:
    users, teams = IssueOwnersActivityAlertStrategy(group=group).get_issue_owner_ids()
    if users:
        create_inbox_items(
            event_type=ISSUE_USER_PR_READY_FOR_REVIEW,
            subject=group,
            data=data,
            actor=actor,
            user_ids=users,
        )
    if teams:
        # Suggested owners can include both a team and one of its members.
        team_only_users: set[int] = set()
        if users:
            members = _get_recipient_user_ids(
                organization_id=group.project.organization_id, user_ids=(), team_ids=teams
            )
            team_only_users = set(members) - users
            teams = set()
        create_inbox_items(
            event_type=ISSUE_TEAM_PR_READY_FOR_REVIEW,
            subject=group,
            data=data,
            actor=actor,
            user_ids=team_only_users,
            team_ids=teams,
        )


def get_inbox_notified_user_ids(activity: Activity) -> set[int]:
    """
    Users who are notified about the activity through their inbox, and so shouldn't also get the
    issue workflow notification or the workflow engine's issue owners notification for it.

    Temporary: remove once inbox notifications replace those notifications (ISWF-3771).
    """
    if activity.type not in _INBOX_NOTIFIED_ACTIVITY_TYPES or activity.group is None:
        return set()

    organization = Organization.objects.get_from_cache(id=activity.project.organization_id)
    if not features.has(
        "organizations:universal-inbox-recording", organization
    ) or not features.has("organizations:universal-inbox-notifications", organization):
        return set()

    data = activity.data or {}
    match activity.type:
        case ActivityType.ASSIGNED.value:
            assignee_id = int(data["assignee"])
            is_team = data.get("assigneeType") == "team"
            user_ids: Iterable[int] = [] if is_team else [assignee_id]
            team_ids: Iterable[int] = [assignee_id] if is_team else []
        case ActivityType.NOTE.value:
            mentions = data.get("mentions", [])
            user_ids = [m["id"] for m in mentions if m["actor_type"] == ActorType.USER]
            team_ids = [m["id"] for m in mentions if m["actor_type"] == ActorType.TEAM]
        case ActivityType.SEER_PR_READY_FOR_REVIEW.value:
            user_ids, team_ids = IssueOwnersActivityAlertStrategy(
                group=activity.group
            ).get_issue_owner_ids()
        case _:
            return set()

    recipient_user_ids = set(
        ISSUE.filter_recipients(
            subject=activity.group,
            user_ids=_get_recipient_user_ids(
                organization_id=organization.id, user_ids=user_ids, team_ids=team_ids
            ),
        )
    )
    if activity.user_id is not None:
        recipient_user_ids.discard(activity.user_id)
    return recipient_user_ids


def _send_notifications[SubjectT, DataT: InboxEventData](
    *,
    organization: Organization,
    event_type: InboxEventType[SubjectT, DataT],
    subject: SubjectT,
    data: DataT,
    events: Sequence[InboxItemEvent],
) -> None:
    from sentry.notifications.platform.service import NotificationService
    from sentry.notifications.platform.strategies.actor_routing import InboxUserRoutingStrategy

    notifier = event_type.notifier
    if notifier is None:
        return

    url = event_type.get_url(
        organization=organization,
        subject_id=event_type.item_type.get_subject_id(subject),
        data=data,
    )
    strategy = InboxUserRoutingStrategy(
        organization_id=organization.id,
        user_ids=[event.inbox_item.user_id for event in events],
        settings_key=event_type.notification_setting,
        project=event_type.item_type.get_project(subject),
    )
    thread_key = event_type.item_type.get_thread_key(subject=subject)
    threading_options = ThreadingOptions(thread_key=thread_key) if thread_key is not None else None
    inbox_item_ids = {event.inbox_item.user_id: event.inbox_item_id for event in events}
    for target in strategy.get_targets():
        if target.provider_key == NotificationProviderKey.PUSH and target.specific_data:
            # Lets the app mark the recipient's inbox item as read.
            target = target.copy(
                update={
                    "specific_data": {
                        **target.specific_data,
                        "inbox_item_id": inbox_item_ids[target.specific_data["user_id"]],
                        "organization_slug": organization.slug,
                    }
                }
            )
        notification = notifier.get_notification_data(
            subject=subject, data=data, url=url, target=target
        )
        if notification is None:
            continue
        NotificationService(data=notification).notify_async(
            targets=[target], threading_options=threading_options
        )


def _get_recipient_user_ids(
    *, organization_id: int, user_ids: Iterable[int], team_ids: Iterable[int]
) -> list[int]:
    members = OrganizationMember.objects.filter(
        Q(user_id__in=user_ids)
        | Q(
            organizationmemberteam__team_id__in=team_ids,
            organizationmemberteam__team__organization_id=organization_id,
            organizationmemberteam__is_active=True,
        ),
        organization_id=organization_id,
        user_is_active=True,
    )
    return [
        user_id
        for user_id in members.values_list("user_id", flat=True).distinct()
        if user_id is not None
    ]
