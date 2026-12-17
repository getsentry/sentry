from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypedDict

from sentry.constants import ObjectStatus
from sentry.inbox.event_data import (
    InboxEventData,
    NotebookCompletedDataResponse,
    NotebookMentionedDataResponse,
    NotebookParticipantAddedDataResponse,
)
from sentry.inbox.registry import inbox_item_event_type_registry, inbox_item_type_registry
from sentry.inbox.response_types import InboxNotebookSubjectResponse
from sentry.inbox.types import InboxEventType, InboxItemType, InboxNotifier, InboxSubject
from sentry.integrations.services.integration.service import integration_service
from sentry.investigations.services.card import get_investigation_card_fields
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.notebooks.access import NOTEBOOK_SCOPES, has_notebooks_access
from sentry.notebooks.models import Notebook, NotebookComment
from sentry.notifications.models.notificationthread import NotificationThreadObjectType
from sentry.notifications.platform.target import IntegrationNotificationTarget
from sentry.notifications.platform.templates.notebook import (
    NotebookMentioned,
    NotebookParticipantAdded,
)
from sentry.notifications.platform.threading import (
    INBOX_NOTEBOOK_THREAD_KEY,
    ThreadingService,
    ThreadKey,
)
from sentry.notifications.platform.types import SLACK_PROVIDERS, NotificationSource
from sentry.notifications.types import NotificationSettingEnum
from sentry.users.services.user.service import user_service

if TYPE_CHECKING:
    from sentry.notifications.platform.types import NotificationData, NotificationTarget


@dataclass(frozen=True, kw_only=True)
class NotebookSubject(InboxSubject):
    def serialize(self) -> InboxNotebookSubjectResponse:
        return {"id": str(self.id), "type": "notebook", "title": self.title, "metadata": {}}


class NotebookItemType(InboxItemType[Notebook]):
    subject_type = "notebook"

    def get_subject_id(self, subject: Notebook) -> str:
        return str(subject.id)

    def get_organization_id(self, subject: Notebook) -> int:
        return subject.organization_id

    def load_subject(self, *, organization: Organization, subject_id: str) -> Notebook | None:
        if not subject_id.isdecimal():
            return None
        return Notebook.objects.get_or_none(id=int(subject_id), organization=organization)

    def get_subjects(
        self, *, organization: Organization, subject_ids: Sequence[str]
    ) -> dict[str, NotebookSubject]:
        ids = [int(subject_id) for subject_id in subject_ids if subject_id.isdecimal()]
        notebooks = Notebook.objects.filter(organization=organization, id__in=ids)
        return {
            str(notebook.id): NotebookSubject(id=notebook.id, title=notebook.title)
            for notebook in notebooks
        }

    def get_url(self, *, organization: Organization, subject_id: str) -> str:
        return organization.absolute_url(
            f"/organizations/{organization.slug}/inbox/notebook/{subject_id}/"
        )

    def filter_recipients(self, *, subject: Notebook, user_ids: Sequence[int]) -> list[int]:
        if not user_ids or not has_notebooks_access(subject.organization):
            return []
        members = OrganizationMember.objects.filter(
            organization_id=subject.organization_id, user_id__in=user_ids, user_is_active=True
        )
        return [
            member.user_id
            for member in members
            if member.user_id is not None and member.get_scopes() & NOTEBOOK_SCOPES
        ]

    @classmethod
    def get_thread_key(cls, *, subject: Notebook) -> ThreadKey:
        # Every notebook inbox event shares this key, so a person's notifications about one
        # investigation thread together whichever event came first.
        return ThreadKey(
            key_type=NotificationSource.NOTEBOOK,
            key_data={INBOX_NOTEBOOK_THREAD_KEY: subject.id},
            object_type=NotificationThreadObjectType.INVESTIGATION,
            object_id=subject.id,
        )


@dataclass(frozen=True, kw_only=True)
class NotebookCompletedData(InboxEventData):
    seer_run_id: int  # Seer DbRunState ID, matching issue inbox events.
    generation: int

    def serialize(self) -> NotebookCompletedDataResponse:
        return {"seerRunId": str(self.seer_run_id), "generation": self.generation}


@dataclass(frozen=True, kw_only=True)
class NotebookMentionedData(InboxEventData):
    comment_id: int
    block_id: int | None = None

    def serialize(self) -> NotebookMentionedDataResponse:
        return {
            "commentId": str(self.comment_id),
            "blockId": str(self.block_id) if self.block_id is not None else None,
        }


@dataclass(frozen=True, kw_only=True)
class NotebookParticipantAddedData(InboxEventData):
    investigation_run_uuid: str  # investigations.WorkflowRun.uuid

    def serialize(self) -> NotebookParticipantAddedDataResponse:
        return {}


@dataclass(frozen=True, kw_only=True)
class NotebookCompletedEventType(InboxEventType[Notebook, NotebookCompletedData]):
    def get_summary(self, *, data: NotebookCompletedData, actor_name: str | None) -> str:
        return "Seer completed the investigation"


@dataclass(frozen=True, kw_only=True)
class NotebookMentionedEventType(InboxEventType[Notebook, NotebookMentionedData]):
    def get_summary(self, *, data: NotebookMentionedData, actor_name: str | None) -> str:
        recipient = "your team" if self.recipient == "team" else "you"
        action = f"{actor_name} mentioned" if actor_name else "Mentioned"
        return f"{action} {recipient}"


@dataclass(frozen=True, kw_only=True)
class NotebookParticipantAddedEventType(InboxEventType[Notebook, NotebookParticipantAddedData]):
    def get_summary(self, *, data: NotebookParticipantAddedData, actor_name: str | None) -> str:
        if actor_name:
            return f"{actor_name} added you to the investigation"
        return "Added you to the investigation"


class NotebookCommonFields(TypedDict):
    """The fields every notebook notification shares, for its `NotebookNotificationData`."""

    organization_id: int
    notebook_title: str
    url: str
    settings_url: str
    summary: str | None
    status: str
    participants: list[str]
    chart_url: str | None
    chart_alt_text: str


def _get_common_fields(*, subject: Notebook, url: str) -> NotebookCommonFields:
    organization = Organization.objects.get_from_cache(id=subject.organization_id)
    # Everything the notification shows is gathered here, in the send task, so rendering needs
    # no lookups. The chart is cached, so recipients after the first reuse it.
    card = get_investigation_card_fields(subject)
    return {
        "organization_id": subject.organization_id,
        "notebook_title": subject.title,
        "url": url,
        "settings_url": organization.absolute_url("settings/account/notifications/inbox/"),
        "summary": card.summary,
        "status": card.status,
        "participants": [person["name"] for person in card.participants],
        "chart_url": card.chart_url,
        "chart_alt_text": card.chart_alt_text,
    }


class NotebookSlackFields(TypedDict, total=False):
    """How a Slack direct message shows the investigation: at most one of these is set."""

    slack_in_thread: bool
    slack_announcement_url: str
    slack_work_object: dict[str, Any]


def _get_slack_fields(
    *, subject: Notebook, target: NotificationTarget, url: str
) -> NotebookSlackFields:
    """
    How a Slack direct message shows the investigation, so the renderer looks nothing up. The
    first of these that applies: nothing more in a DM thread whose first message already shows
    it, a preview of its channel announcement if the recipient can see that channel, or its Work
    Object card if the app can post one. Nothing, for any other delivery.
    """
    if not (
        isinstance(target, IntegrationNotificationTarget) and target.provider_key in SLACK_PROVIDERS
    ):
        return {}
    # Importing the Slack integration package at module level creates an import cycle.
    from sentry.integrations.slack.work_objects.investigations import build_investigation_entity
    from sentry.seer.entrypoints.slack.investigation import (
        can_post_work_object,
        get_visible_announcement_url,
    )

    thread_key = NOTEBOOK.get_thread_key(subject=subject)
    thread = ThreadingService.resolve(
        threading_lookup={
            "key_type": thread_key.key_type,
            "key_data": thread_key.key_data,
            "provider_key": target.provider_key,
            "target_id": target.resource_id,
        }
    )
    if thread is not None:
        return {"slack_in_thread": True}

    announcement_url = get_visible_announcement_url(
        investigation=subject,
        integration_id=target.integration_id,
        slack_user_id=target.resource_id,
    )
    if announcement_url is not None:
        return {"slack_announcement_url": announcement_url}

    integration = integration_service.get_integration(
        integration_id=target.integration_id,
        organization_id=subject.organization_id,
        status=ObjectStatus.ACTIVE,
    )
    organization = Organization.objects.get_from_cache(id=subject.organization_id)
    if integration is not None and can_post_work_object(
        organization=organization, integration=integration
    ):
        entity = build_investigation_entity(notebook=subject, integration=integration, url=url)
        return {"slack_work_object": entity.to_dict()}
    return {}


@dataclass(frozen=True, kw_only=True)
class NotebookMentionedNotifier(InboxNotifier[Notebook, NotebookMentionedData]):
    recipient: Literal["team", "user"] = "user"

    def get_notification_data(
        self,
        *,
        subject: Notebook,
        data: NotebookMentionedData,
        url: str,
        target: NotificationTarget,
    ) -> NotificationData | None:
        # A mention is only worth sending with its comment. Comments are deleted outright, so a
        # missing one was taken back: skip the recipient, as for deleted issue activity.
        comment = NotebookComment.objects.get_or_none(id=data.comment_id, notebook=subject)
        if comment is None:
            return None
        author = (
            user_service.get_user(user_id=comment.author_id)
            if comment.author_id is not None
            else None
        )
        return NotebookMentioned(
            **_get_common_fields(subject=subject, url=url),
            **_get_slack_fields(subject=subject, target=target, url=url),
            actor_name=author.get_display_name() if author is not None else None,
            team_mention=self.recipient == "team",
            comment_text=comment.body,
        )


class NotebookParticipantAddedNotifier(InboxNotifier[Notebook, NotebookParticipantAddedData]):
    def get_notification_data(
        self,
        *,
        subject: Notebook,
        data: NotebookParticipantAddedData,
        url: str,
        target: NotificationTarget,
    ) -> NotificationData:
        return NotebookParticipantAdded(
            **_get_common_fields(subject=subject, url=url),
            **_get_slack_fields(subject=subject, target=target, url=url),
        )


NOTEBOOK = NotebookItemType()
inbox_item_type_registry.register(NOTEBOOK.subject_type)(NOTEBOOK)

NOTEBOOK_COMPLETED = NotebookCompletedEventType(
    event_type="notebook.completed",
    item_type=NOTEBOOK,
    data_class=NotebookCompletedData,
    notification_setting=NotificationSettingEnum.INBOX_INVESTIGATIONS,
)
NOTEBOOK_USER_MENTIONED = NotebookMentionedEventType(
    event_type="notebook.user_mentioned",
    item_type=NOTEBOOK,
    data_class=NotebookMentionedData,
    notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    notifier=NotebookMentionedNotifier(),
)
NOTEBOOK_TEAM_MENTIONED = NotebookMentionedEventType(
    recipient="team",
    event_type="notebook.team_mentioned",
    item_type=NOTEBOOK,
    data_class=NotebookMentionedData,
    notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
    notifier=NotebookMentionedNotifier(recipient="team"),
)
NOTEBOOK_PARTICIPANT_ADDED = NotebookParticipantAddedEventType(
    event_type="notebook.participant_added",
    item_type=NOTEBOOK,
    data_class=NotebookParticipantAddedData,
    # The Investigation setting covers being added to an investigation and its completion status,
    # so Issue Assignment only covers issues.
    notification_setting=NotificationSettingEnum.INBOX_INVESTIGATIONS,
    notifier=NotebookParticipantAddedNotifier(),
)

inbox_item_event_type_registry.register(NOTEBOOK_COMPLETED.event_type)(NOTEBOOK_COMPLETED)
inbox_item_event_type_registry.register(NOTEBOOK_USER_MENTIONED.event_type)(NOTEBOOK_USER_MENTIONED)
inbox_item_event_type_registry.register(NOTEBOOK_TEAM_MENTIONED.event_type)(NOTEBOOK_TEAM_MENTIONED)
inbox_item_event_type_registry.register(NOTEBOOK_PARTICIPANT_ADDED.event_type)(
    NOTEBOOK_PARTICIPANT_ADDED
)
