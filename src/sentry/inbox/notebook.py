from collections.abc import Sequence
from dataclasses import dataclass

from sentry.inbox.event_data import (
    InboxEventData,
    NotebookCompletedDataResponse,
    NotebookMentionedDataResponse,
    NotebookParticipantAddedDataResponse,
)
from sentry.inbox.registry import inbox_item_event_type_registry, inbox_item_type_registry
from sentry.inbox.response_types import InboxNotebookSubjectResponse
from sentry.inbox.types import InboxEventType, InboxItemType, InboxSubject
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.notebooks.access import NOTEBOOK_SCOPES, has_notebooks_access
from sentry.notebooks.models import Notebook
from sentry.notifications.types import NotificationSettingEnum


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
)
NOTEBOOK_TEAM_MENTIONED = NotebookMentionedEventType(
    recipient="team",
    event_type="notebook.team_mentioned",
    item_type=NOTEBOOK,
    data_class=NotebookMentionedData,
    notification_setting=NotificationSettingEnum.INBOX_MENTIONS,
)
NOTEBOOK_PARTICIPANT_ADDED = NotebookParticipantAddedEventType(
    event_type="notebook.participant_added",
    item_type=NOTEBOOK,
    data_class=NotebookParticipantAddedData,
    # The Investigation setting covers being added to an investigation and its completion status,
    # so Issue Assignment only covers issues.
    notification_setting=NotificationSettingEnum.INBOX_INVESTIGATIONS,
)

inbox_item_event_type_registry.register(NOTEBOOK_COMPLETED.event_type)(NOTEBOOK_COMPLETED)
inbox_item_event_type_registry.register(NOTEBOOK_USER_MENTIONED.event_type)(NOTEBOOK_USER_MENTIONED)
inbox_item_event_type_registry.register(NOTEBOOK_TEAM_MENTIONED.event_type)(NOTEBOOK_TEAM_MENTIONED)
inbox_item_event_type_registry.register(NOTEBOOK_PARTICIPANT_ADDED.event_type)(
    NOTEBOOK_PARTICIPANT_ADDED
)
