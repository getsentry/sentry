"""
Types for the group action log. No Django dependencies — safe to import anywhere.
"""

from __future__ import annotations

import abc
import dataclasses
from datetime import datetime
from enum import IntEnum, StrEnum
from typing import Any, ClassVar, Literal, NotRequired, Optional, TypeAlias, TypedDict

import meteorjson as orjson
from pydantic import BaseModel, Field

from sentry.issues.impact.types import ImpactCitation

# NOTE: Underspecified schema; don't copy this. See the GroupAction docstring.
# `int` comes first so pydantic keeps pr_number an int; with `str` first it coerced it to one.
SeerPullRequestItem: TypeAlias = dict[str, str | dict[str, int | str]]


class GroupActorType(IntEnum):
    SYSTEM = 0
    USER = 1
    # An integration (Sentry App) acting via its token; actor_id is the SentryApp id.
    # internal vs public is derived from SentryApp.status at read time, not a separate type.
    SENTRY_APP = 2
    # An organization-scoped token (OrgAuthToken, or legacy ApiKey); actor_id is the org id.
    ORG = 3


@dataclasses.dataclass(frozen=True)
class GroupActionActor:
    """
    Who initiated an action. Use the constructors: user(id) for a human, sentry_app(id) for
    an integration token, org(id) for an org-scoped token, or SYSTEM_ACTOR for Sentry itself.
    """

    actor_type: GroupActorType
    actor_id: int

    @classmethod
    def user(cls, user_id: int) -> GroupActionActor:
        return cls(actor_type=GroupActorType.USER, actor_id=user_id)

    @classmethod
    def sentry_app(cls, sentry_app_id: int) -> GroupActionActor:
        return cls(actor_type=GroupActorType.SENTRY_APP, actor_id=sentry_app_id)

    @classmethod
    def org(cls, organization_id: int) -> GroupActionActor:
        return cls(actor_type=GroupActorType.ORG, actor_id=organization_id)


# Default GroupActionActor for Sentry-initiated actions.
SYSTEM_ACTOR = GroupActionActor(actor_type=GroupActorType.SYSTEM, actor_id=0)


class GroupActionType(IntEnum):
    """
    Action kinds stored in GroupActionLogEntry.type.

    To add a new kind: add a value here, then add a corresponding
    GroupAction subclass below (read the GroupAction docstring first).
    Values need not be contiguous, and must never be reused.
    """

    VIEW = 0
    MERGE_INTO_OTHER = 7
    DELETE = 9
    BOOKMARK = 10
    COMMENT_EDIT = 12
    COMMENT_DELETE = 13
    SUBSCRIBE = 14
    UNSUBSCRIBE = 15
    TRIGGER_AUTOFIX = 17
    CREATE_EXTERNAL_ISSUE = 18
    LINK_EXTERNAL_ISSUE = 19
    UNLINK_EXTERNAL_ISSUE = 20
    CREATE_PLATFORM_EXTERNAL_ISSUE = 21
    LINK_PLATFORM_EXTERNAL_ISSUE = 22
    UNLINK_PLATFORM_EXTERNAL_ISSUE = 23
    AUTOFIX_PR_CREATED = 24
    ROOT_CAUSE_IDENTIFIED = 26
    AUTOFIX_CODING_COMPLETE = 27
    PULL_REQUEST_CLOSED = 29
    RECONCILE_STATUS = 30
    PULL_REQUEST_REOPENED = 31
    PULL_REQUEST_MERGED = 32
    PULL_REQUEST_UNLINKED = 33
    FIRST_SEEN = 34
    IMPACT_ASSESSMENT = 35
    INVESTIGATION_LINKED = 36
    INVESTIGATION_STARTED = 37

    # Certain GroupActions are mirrors of Activity records.
    # (See ACTIVITY_TYPE_TO_GROUP_ACTION_TYPE for the mapping.)
    # By convention, those GroupActionTypes are set to 1000 + the ActivityType value.

    RESOLVE = 1001
    UNRESOLVE = 1002
    ARCHIVE = 1003
    SET_PUBLIC = 1004
    SET_PRIVATE = 1005
    SET_REGRESSED = 1006
    CREATE_ISSUE = 1007
    COMMENT = 1008
    # Note that ActivityTypes 9 & 10 are not Group-level, so they are not carried here.
    ASSIGN = 1011
    UNASSIGN = 1012
    SET_RESOLVED_IN_RELEASE = 1013
    MERGE_FROM_OTHER = 1014
    SET_RESOLVED_BY_AGE = 1015
    SET_RESOLVED_IN_COMMIT = 1016
    DEPLOY = 1017
    NEW_PROCESSING_ISSUES = 1018
    UNMERGE_SOURCE = 1019
    UNMERGE_DESTINATION = 1020
    RESOLVED_IN_PULL_REQUEST = 1021
    REPROCESS = 1022
    MARK_REVIEWED = 1023
    AUTO_SET_ONGOING = 1024
    SET_ESCALATING = 1025
    SET_PRIORITY = 1026
    DELETED_ATTACHMENT = 1027
    REFERENCED_IN_COMMIT = 1028
    SEER_RCA_STARTED = 1029
    SEER_RCA_COMPLETED = 1030
    SEER_SOLUTION_STARTED = 1031
    SEER_SOLUTION_COMPLETED = 1032
    SEER_CODING_STARTED = 1033
    SEER_CODING_COMPLETED = 1034
    SEER_PR_CREATED = 1035
    SEER_ITERATION_STARTED = 1036
    SEER_ITERATION_COMPLETED = 1037
    SEER_PR_READY_FOR_REVIEW = 1038
    SMART_ASSIGNMENT_COMPLETED = 1043
    SEER_STOPPED = 1045


class ActionSource(StrEnum):
    WEB = "web"
    SENTRY_CLI = "sentry-cli"
    API = "api"
    SYSTEM = "system"
    MCP = "mcp"
    SEER_EXPLORER = "seer:explorer"
    SEER_INVESTIGATION = "seer:investigation"
    SEER_SLACK = "seer:slack"
    SLACK = "slack"
    SLACK_STAGING = "slack_staging"
    DISCORD = "discord"
    MSTEAMS = "msteams"
    GITHUB = "github"
    GITHUB_ENTERPRISE = "github_enterprise"
    CURSOR_ORIGIN = "cursor_origin"
    GITLAB = "gitlab"
    JIRA = "jira"
    JIRA_SERVER = "jira_server"
    AZURE_DEVOPS = "vsts"
    BITBUCKET = "bitbucket"
    BITBUCKET_SERVER = "bitbucket_server"
    PAGERDUTY = "pagerduty"
    OPSGENIE = "opsgenie"
    PERFORCE = "perforce"
    EMAIL = "email"
    UNKNOWN = (
        "unknown"  # fallback when ActionContext is missing; indicates a gap in instrumentation
    )


COMMIT_ACTION_TYPES = {
    GroupActionType.SET_RESOLVED_IN_COMMIT.value,
    GroupActionType.REFERENCED_IN_COMMIT.value,
}

ACTION_TYPES_WITH_COMMIT_DATA = {
    *COMMIT_ACTION_TYPES,
    GroupActionType.SET_RESOLVED_IN_RELEASE.value,
}

COMMENT_ACTION_TYPES = {
    GroupActionType.COMMENT.value,
    GroupActionType.COMMENT_EDIT.value,
    GroupActionType.COMMENT_DELETE.value,
}

PULL_REQUEST_ACTION_TYPES = {
    GroupActionType.RESOLVED_IN_PULL_REQUEST.value,
    GroupActionType.PULL_REQUEST_CLOSED.value,
    GroupActionType.PULL_REQUEST_REOPENED.value,
    GroupActionType.PULL_REQUEST_MERGED.value,
    GroupActionType.PULL_REQUEST_UNLINKED.value,
}


class GroupAction(BaseModel, abc.ABC):
    """
    Typed payload for a group action log entry. Frozen after construction.

    Action log entries are retained effectively indefinitely and are never migrated. A
    payload written today will be read back years from now with ``cls(**entry.data)``,
    using whatever this subclass looks like at that point. The subclass, its types, and its
    docs *are* the schema: anyone must be able to interpret any stored payload from those
    alone, without knowing what code wrote it or when.

    Defining a subclass:

    - Payloads must never be implementation-defined. Avoid open-ended types such as
      ``dict[str, Any]`` or ``list[dict[str, str | dict[str, str]]]``; it's impossible to
      tell what those contain, or whether a value from two years ago means the same thing
      as one written today. Use nested ``BaseModel`` types, ``Literal``, or enums. Existing
      fields marked ``NOTE: Underspecified schema`` are debt, not precedent.
    - When the source data is loosely shaped (an upstream API response, ``Activity.data``),
      translate it into a fixed shape when publishing rather than storing it as-is.
    - Document anything the type doesn't say: which model an ID refers to, units, and what
      ``None`` means.

    Avoid adding a second timestamp for when the action happened (``occurred_at``,
    ``happened_at``, etc.):

    - The log is ordered by ``date_added``, and that order is canonical. A second timestamp
      can disagree with that order, and every consumer then has to special-case it instead of
      just reading ``date_added``.
    - ``date_added`` can lag the real event, especially when the outbox isn't flushed on
      commit (see ``GroupActionLogEntry.date_added``). That lag is only visible when
      compared against some other record of the event's time; out-of-order entries are
      visible to every consumer. Prefer correct order over precise wall-clock time.
    - Prefer publishing with the default flush on commit: it's cheap, keeps ``date_added``
      accurate, and keeps derived data up to date. If the event already happened and its
      true time matters, backfill the entry with that ``date_added`` (see ``backfill.py``)
      instead of adding a separate timestamp. Backfill is cheap too; don't avoid it for
      performance reasons.
    - Timestamps that describe something other than when this action occurred are fine, e.g.
      ``IgnoreAction.ignore_until``.

    Evolving a subclass:

    - Every payload already stored must still parse and must still mean the same thing.
      Never change the meaning of an existing field, and never reuse a GroupActionType value.
    - Add new fields as optional with a default. If a legacy shape needs reinterpreting,
      translate it explicitly on read (e.g. with ``@root_validator(pre=True)``) rather than
      leaving it ambiguous.
    - Unknown keys are ignored when parsing, so removing or renaming a field silently drops
      that data from old payloads. Changing a field's type can also silently coerce old
      values (pydantic v1 tries ``Union`` members left to right).
    - Add a test that parses a literal snapshot of a currently-stored payload and asserts how
      it's interpreted, so later changes can't break old payloads unnoticed.
    - If the change is significant, add a new GroupActionType and subclass instead, and keep
      the old one registered so existing entries still parse.
    """

    _registry: ClassVar[dict[GroupActionType, type[GroupAction]]] = {}
    _user_visible_types: ClassVar[set[GroupActionType]] = set()

    user_visible: ClassVar[bool] = False

    class Config:
        frozen = True

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not getattr(cls.get_type, "__isabstractmethod__", False):
            action_type = cls.get_type()
            existing = cls._registry.get(action_type)
            if existing is not None:
                raise TypeError(
                    f"Duplicate GroupAction registration for {action_type!r}: "
                    f"{cls.__name__} conflicts with {existing.__name__}"
                )
            cls._registry[action_type] = cls
            if cls.user_visible:
                cls._user_visible_types.add(action_type)

    @classmethod
    @abc.abstractmethod
    def get_type(cls) -> GroupActionType: ...

    @classmethod
    def by_type(cls, action_type: GroupActionType) -> type[GroupAction] | None:
        return cls._registry.get(action_type)

    @classmethod
    def get_user_visible_types(cls) -> frozenset[GroupActionType]:
        return frozenset(cls._user_visible_types)

    def json_dict(self) -> dict[str, Any]:
        """The action as JSON-safe data for storage; unlike dict(), datetimes become ISO 8601."""
        data = orjson.loads(self.json())
        return data


class ViewAction(GroupAction):
    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.VIEW


class FirstSeenAction(GroupAction):
    """The group was created. Published exactly once per group, keyed by first_seen_idempotency_key()."""

    user_visible = True
    # When this group was first seen; may be more accurate than the entry's date_added.
    # Due to merges, a group can be first seen multiple times; consumers should usually
    # ignore all but the first.
    first_seen: datetime

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.FIRST_SEEN


def first_seen_idempotency_key(group_id: int) -> str:
    # Temporary convention so the backfill can't duplicate live entries. Once the backfill
    # is finished, we can stop using this.
    return f"first_seen:{group_id}"


class ResolveAction(GroupAction):
    user_visible = True

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.RESOLVE


class UnresolveAction(GroupAction):
    user_visible = True
    event_id: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.UNRESOLVE


class ArchiveAction(GroupAction):
    user_visible = True
    ignore_count: Optional[int] = None
    ignore_duration: Optional[int] = None
    ignore_until: Optional[str] = None
    ignore_user_count: Optional[int] = None
    ignore_user_window: Optional[int] = None
    ignore_window: Optional[int] = None
    ignore_until_escalating: Optional[bool] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.ARCHIVE


class AssignAction(GroupAction):
    user_visible = True
    assignee: Optional[str] = None
    assignee_email: Optional[str] = None
    assignee_name: Optional[str] = None
    assignee_type: Optional[str] = None
    integration: Optional[str] = None
    rule: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.ASSIGN


class UnassignAction(GroupAction):
    user_visible = True

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.UNASSIGN


class SetPriorityAction(GroupAction):
    user_visible = True
    priority: str
    reason: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_PRIORITY


class MergeIntoOtherAction(GroupAction):
    # Hidden since merging moves this entry onto the surviving group, where it would only
    # point back at that group. MergeFromOtherAction represents the merge there.
    user_visible = False
    counterpart_group_id: int

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.MERGE_INTO_OTHER


class MergeFromOtherAction(GroupAction):
    user_visible = True
    counterpart_group_ids: list[int]

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.MERGE_FROM_OTHER


class DeleteAction(GroupAction):
    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.DELETE


class BookmarkAction(GroupAction):
    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.BOOKMARK


class SentryActorRef(BaseModel):
    id: int
    actor_type: Literal["User", "Team"]
    slug: str | None


class CommentAction(GroupAction):
    """Comment creation. Current content lives in the Activity NOTE row."""

    comment_id: int  # Activity NOTE ID
    # Historical payloads include content; new producers may omit it.
    text: Optional[str] = None
    mentions: Optional[list[SentryActorRef]] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.COMMENT


class CommentEditAction(GroupAction):
    """Comment edit. The ID kind distinguishes historical GAL references from comments."""

    comment_id: int
    # Missing in historical payloads: comment_id refers to the original COMMENT GAL row.
    # "comment" means the comment's own ID (currently Activity NOTE), independent of any creation event.
    comment_id_kind: Literal["group_action_log", "comment"] = "group_action_log"
    text: Optional[str] = None
    mentions: Optional[list[SentryActorRef]] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.COMMENT_EDIT


class CommentDeleteAction(GroupAction):
    """Comment deletion. The referenced comment may no longer exist."""

    comment_id: int
    # Same reference semantics as CommentEditAction; omitted means the original GAL row.
    comment_id_kind: Literal["group_action_log", "comment"] = "group_action_log"

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.COMMENT_DELETE


class SubscribeAction(GroupAction):
    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SUBSCRIBE


class UnsubscribeAction(GroupAction):
    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.UNSUBSCRIBE


class MarkReviewedAction(GroupAction):
    user_visible = True

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.MARK_REVIEWED


class TriggerAutofixAction(GroupAction):
    user_visible = True
    referrer: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.TRIGGER_AUTOFIX


class CreateExternalIssueAction(GroupAction):
    # Hidden while the CREATE_ISSUE Activity is still written, since its mirrored
    # CreateIssueAction already represents this.
    user_visible = False
    provider: str
    external_issue_key: str

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.CREATE_EXTERNAL_ISSUE


class LinkExternalIssueAction(GroupAction):
    # Hidden while the CREATE_ISSUE Activity is still written, since its mirrored
    # CreateIssueAction already represents this.
    user_visible = False
    provider: str
    external_issue_key: str

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.LINK_EXTERNAL_ISSUE


class UnlinkExternalIssueAction(GroupAction):
    user_visible = True
    provider: str
    external_issue_key: str

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.UNLINK_EXTERNAL_ISSUE


class CreatePlatformExternalIssueAction(GroupAction):
    # Hidden while the CREATE_ISSUE Activity is still written, since its mirrored
    # CreateIssueAction already represents this.
    user_visible = False
    service_type: str
    display_name: str
    web_url: str

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.CREATE_PLATFORM_EXTERNAL_ISSUE


class LinkPlatformExternalIssueAction(GroupAction):
    # Hidden while the CREATE_ISSUE Activity is still written, since its mirrored
    # CreateIssueAction already represents this.
    user_visible = False
    service_type: str
    display_name: str
    web_url: str

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.LINK_PLATFORM_EXTERNAL_ISSUE


class UnlinkPlatformExternalIssueAction(GroupAction):
    user_visible = True
    service_type: str
    display_name: str
    web_url: str

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.UNLINK_PLATFORM_EXTERNAL_ISSUE


class AutofixPrCreatedAction(GroupAction):
    run_id: str | None = None
    # NOTE: Underspecified schema; don't copy this. See the GroupAction docstring.
    pull_requests: list[dict[str, object]]

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.AUTOFIX_PR_CREATED


class ResolvedInPullRequestAction(GroupAction):
    user_visible = True
    pull_request: Optional[int] = None  # PullRequest model ID

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.RESOLVED_IN_PULL_REQUEST


class RootCauseIdentifiedAction(GroupAction):
    """Seer (or a human) identified the root cause of an issue."""

    run_id: str | None = None
    summary: str | None = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.ROOT_CAUSE_IDENTIFIED


class AutofixCodingCompleteAction(GroupAction):
    """Seer finished writing a fix (code ready, PR not yet created)."""

    run_id: str | None = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.AUTOFIX_CODING_COMPLETE


class SetRegressedAction(GroupAction):
    user_visible = True
    event_id: Optional[str] = None
    version: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_REGRESSED


class PullRequestClosedAction(GroupAction):
    user_visible = True
    pull_request: Optional[int | str] = None  # PullRequest model ID
    # Whether the issue has other linked PRs still open when this one closed
    has_other_open_prs: Optional[bool] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.PULL_REQUEST_CLOSED


class PullRequestReopenedAction(GroupAction):
    user_visible = True
    pull_request: int

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.PULL_REQUEST_REOPENED


class PullRequestMergedAction(GroupAction):
    user_visible = True
    pull_request: int
    has_other_open_prs: Optional[bool] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.PULL_REQUEST_MERGED


class PullRequestUnlinkedAction(GroupAction):
    user_visible = True
    pull_request: int
    has_other_open_prs: Optional[bool] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.PULL_REQUEST_UNLINKED


class ImpactAssessmentAction(GroupAction):
    user_visible = True

    score: float | None = Field(default=None, ge=0, le=100)
    description: str
    citations: list[ImpactCitation]
    source_event_id: str
    # Null for assessments delivered before these were recorded.
    run_uuid: str | None = None
    prompt_version: str | None = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.IMPACT_ASSESSMENT


class InvestigationLinkedAction(GroupAction):
    """A completed Seer investigation found this group relevant to what it investigated.

    Published at most once per investigation and group. Links are never withdrawn, so a
    later run that no longer links the group leaves this entry in place.
    """

    user_visible = True

    notebook_id: int  # notebooks.Notebook ID; the notebook may since have been deleted
    # Seer's ID for the hypothesis whose evidence named the group. Only meaningful within
    # that investigation's projection.
    hypothesis_id: str = Field(max_length=128)
    # That hypothesis's statement. Seer derives hypothesis IDs from the statement, so it
    # can't change for this ID.
    hypothesis_statement: str = Field(max_length=2_000)
    # Seer's one-sentence explanation of why the group is relevant, or None if it gave none.
    reason: Optional[str] = Field(default=None, max_length=1_000)

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.INVESTIGATION_LINKED


class InvestigationStartedAction(GroupAction):
    """A Seer investigation started directly from this group.

    Published once, when the investigation is created. The actor is whoever started it:
    a user from the issue page or Slack, or the system for an automation.
    """

    user_visible = True

    notebook_id: int  # notebooks.Notebook ID; the notebook may since have been deleted

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.INVESTIGATION_STARTED


class GroupActionLogPayload(TypedDict):
    """Outbox payload for GROUP_ACTION_LOG_EVENT. Shared by producer and receiver."""

    group_id: int
    project_id: int
    type: int
    actor_type: int
    actor_id: int
    source: str
    data: dict[str, Any]
    force_async_derived: bool
    idempotency_key: NotRequired[str]


class SetPublicAction(GroupAction):
    user_visible = True
    # No activity data.

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_PUBLIC


class SetPrivateAction(GroupAction):
    user_visible = True
    # No activity data.

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_PRIVATE


class CreateIssueAction(GroupAction):
    user_visible = True
    title: str
    provider: str
    location: str
    label: str
    new: Optional[bool] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.CREATE_ISSUE


class SetResolvedInReleaseAction(GroupAction):
    user_visible = True
    version: Optional[str] = None
    current_release_version: Optional[str] = None
    commit: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_RESOLVED_IN_RELEASE


class SetResolvedByAgeAction(GroupAction):
    user_visible = True
    auto_resolve_age_threshold: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_RESOLVED_BY_AGE


class SetResolvedInCommitAction(GroupAction):
    user_visible = True
    commit: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_RESOLVED_IN_COMMIT


class DeployAction(GroupAction):
    deploy_id: int
    version: str
    environment: str

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.DEPLOY


class NewProcessingIssuesAction(GroupAction):
    reprocessing_active: bool
    # NOTE: Underspecified schema; don't copy this. See the GroupAction docstring.
    issues: list[dict[str, str | dict[str, str]]]

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.NEW_PROCESSING_ISSUES


class UnmergeSourceAction(GroupAction):
    user_visible = True
    destination_id: int
    fingerprints: list[str]

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.UNMERGE_SOURCE


class UnmergeDestinationAction(GroupAction):
    user_visible = True
    source_id: int
    fingerprints: list[str]

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.UNMERGE_DESTINATION


class ReprocessAction(GroupAction):
    user_visible = True
    event_count: Optional[int] = None
    old_group_id: Optional[int] = None
    new_group_id: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.REPROCESS


class AutoSetOngoingAction(GroupAction):
    user_visible = True
    after_days: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.AUTO_SET_ONGOING


class SetEscalatingAction(GroupAction):
    user_visible = True
    event_id: Optional[str] = None
    forecast: Optional[int] = None
    # NOTE: Underspecified schema; don't copy this. See the GroupAction docstring.
    expired_snooze: Optional[dict[str, int | str | None]] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SET_ESCALATING


class DeletedAttachmentAction(GroupAction):
    user_visible = True
    # No activity data.

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.DELETED_ATTACHMENT


class ReferencedInCommitAction(GroupAction):
    user_visible = True
    commit: int

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.REFERENCED_IN_COMMIT


class SeerRCAStartedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_RCA_STARTED


class SeerRCACompletedAction(GroupAction):
    user_visible = True
    run_id: Optional[int | str] = None
    summary: Optional[str] = None
    # NOTE: Underspecified schema; don't copy this. See the GroupAction docstring.
    root_cause: Optional[dict[str, str | list[str]]] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_RCA_COMPLETED


class SeerSolutionStartedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_SOLUTION_STARTED


class SeerSolutionCompletedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None
    # NOTE: Underspecified schema; don't copy this. See the GroupAction docstring.
    solution: Optional[dict[str, str | list[dict[str, str]]]] = None
    summary: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_SOLUTION_COMPLETED


class SeerCodingStartedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_CODING_STARTED


class SeerCodingCompletedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None
    # NOTE: Underspecified schema; don't copy this. See the GroupAction docstring.
    changes: Optional[list[dict[str, str | int]]] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_CODING_COMPLETED


class SeerPRCreatedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None
    pull_requests: Optional[list[SeerPullRequestItem]] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_PR_CREATED


class SeerPRReadyForReviewAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None
    # Same PR as SeerPRCreatedAction, but will not be in draft mode
    pull_requests: Optional[list[SeerPullRequestItem]] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_PR_READY_FOR_REVIEW


class SeerStoppedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None
    reason: Optional[str] = Field(None, description="Why Seer stopped instead of fixing the issue")
    suggestion: Optional[str] = Field(None, description="What Seer suggests doing instead")

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_STOPPED


class SeerIterationStartedAction(GroupAction):
    user_visible = True
    run_id: Optional[int] = None
    referrer: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_ITERATION_STARTED


class SeerIterationCompletedAction(GroupAction):
    user_visible = True

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SEER_ITERATION_COMPLETED


class SmartAssignmentCompletedAction(GroupAction):
    user_visible = False
    run_id: int
    run_uuid: str
    predicted_assignee_user_ids: list[int | None]

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.SMART_ASSIGNMENT_COMPLETED


class ReconcileStatusAction(GroupAction):
    """Force-set the derived status to a known-correct value.

    Used when out-of-log information (e.g. the Group model) disagrees with
    the derived status computed from the action log.
    """

    # Must stay in sync with IssueStatus in sentry.issues.derived.features.
    status: Literal["open", "closed"]
    reason: Optional[str] = None

    @classmethod
    def get_type(cls) -> GroupActionType:
        return GroupActionType.RECONCILE_STATUS
