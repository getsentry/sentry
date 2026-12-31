from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sentry.integrations.base import IntegrationDomain
from sentry.integrations.messaging.spec import MessagingIntegrationSpec
from sentry.integrations.utils.metrics import IntegrationEventLifecycleMetric
from sentry.models.organization import Organization
from sentry.organizations.services.organization import RpcOrganization
from sentry.users.models import User
from sentry.users.services.user import RpcUser


class MessagingInteractionType(StrEnum):
    """A way in which a user can interact with Sentry through a messaging app."""

    # Direct interactions with the user
    HELP = "HELP"
    LINK_IDENTITY = "LINK_IDENTITY"
    UNLINK_IDENTITY = "UNLINK_IDENTITY"
    LINK_TEAM = "LINK_TEAM"
    UNLINK_TEAM = "UNLINK_TEAM"
    SET_DEFAULT_ORG = "SET_DEFAULT_ORG"
    UNSET_DEFAULT_ORG = "UNSET_DEFAULT_ORG"
    SEER_CHAT_MODEL = "SEER_CHAT_MODEL"

    # Interactions on Issues
    STATUS = "STATUS"
    ARCHIVE_DIALOG = "ARCHIVE_DIALOG"
    ARCHIVE = "ARCHIVE"
    ASSIGN_DIALOG = "ASSIGN_DIALOG"
    ASSIGN = "ASSIGN"
    UNASSIGN = "ASSIGN"
    RESOLVE_DIALOG = "RESOLVE_DIALOG"
    RESOLVE = "RESOLVE"
    UNRESOLVE = "UNRESOLVE"
    IGNORE = "IGNORE"
    MARK_ONGOING = "MARK_ONGOING"
    VIEW_SUBMISSION = "VIEW_SUBMISSION"
    SEER_AUTOFIX_START = "SEER_AUTOFIX_START"
    SEER_AUTOFIX_HANDOFF = "SEER_AUTOFIX_HANDOFF"
    APP_MENTION = "APP_MENTION"
    DIRECT_MESSAGE = "DIRECT_MESSAGE"
    ASSISTANT_THREAD_STARTED = "ASSISTANT_THREAD_STARTED"
    REACTION_ADDED = "REACTION_ADDED"
    PRESENT_ENTITY_DETAILS = "PRESENT_ENTITY_DETAILS"

    # Automatic behaviors
    PROCESS_SHARED_LINK = "PROCESS_SHARED_LINK"
    UNFURL_LINK = "UNFURL_LINK"
    UNFURL_ISSUES = "UNFURL_ISSUES"
    UNFURL_DISCOVER = "UNFURL_DISCOVER"
    UNFURL_EXPLORE = "UNFURL_EXPLORE"
    UNFURL_DASHBOARDS = "UNFURL_DASHBOARDS"
    UNFURL_WORK_OBJECTS = "UNFURL_WORK_OBJECTS"

    GET_PARENT_NOTIFICATION = "GET_PARENT_NOTIFICATION"

    SEND_INCIDENT_ALERT_NOTIFICATION = "SEND_INCIDENT_ALERT_NOTIFICATION"
    SEND_ISSUE_ALERT_NOTIFICATION = "SEND_ISSUE_ALERT_NOTIFICATION"
    SEND_ACTIVITY_ALERT_NOTIFICATION = "SEND_ACTIVITY_ALERT_NOTIFICATION"

    SEND_ACTIVITY_NOTIFICATION = "SEND_ACTIVITY_NOTIFICATION"
    SEND_GENERIC_NOTIFICATION = "SEND_GENERIC_NOTIFICATION"

    def __str__(self) -> str:
        return self.value.lower()


@dataclass
class MessagingInteractionEvent(IntegrationEventLifecycleMetric):
    """An instance to be recorded of a user interacting through a messaging app."""

    interaction_type: MessagingInteractionType
    spec: MessagingIntegrationSpec

    # Optional attributes to populate extras
    user: User | RpcUser | None = None
    organization: Organization | RpcOrganization | None = None

    def get_integration_domain(self) -> IntegrationDomain:
        return IntegrationDomain.MESSAGING

    def get_integration_name(self) -> str:
        return self.spec.provider_slug

    def get_interaction_type(self) -> str:
        return str(self.interaction_type)

    def get_extras(self) -> Mapping[str, Any]:
        return {
            "user_id": (self.user.id if self.user else None),
            "organization_id": (self.organization.id if self.organization else None),
        }


class MessageCommandHaltReason(StrEnum):
    """Common reasons why a messaging command may halt without success/failure."""

    # Identity Linking
    ALREADY_LINKED = "already_linked"
    NOT_LINKED = "not_linked"

    # Team Linking
    LINK_FROM_CHANNEL = "link_from_channel"
    LINK_USER_FIRST = "link_user_first"
    TEAM_NOT_LINKED = "team_not_linked"
    INSUFFICIENT_ROLE = "insufficient_role"

    # Setting a default organization
    MISSING_ORG_SLUG = "missing_org_slug"
    ORG_NOT_FOUND = "org_not_found"

    # Picking the Seer chat model
    NO_SEER_ORG = "no_seer_org"
    MODEL_SELECTION_UNAVAILABLE = "model_selection_unavailable"
    INVALID_MODEL_SELECTION = "invalid_model_selection"


class MessageCommandFailureReason(StrEnum):
    """Common reasons why a messaging command may fail."""

    MISSING_DATA = "missing_data"
    INVALID_STATE = "invalid_state"


class MessageInteractionFailureReason(StrEnum):
    """Common reasons why a messaging interaction may fail."""

    MISSING_ACTION = "missing_action"


class SeerSlackHaltReason(StrEnum):
    """Reasons why a Seer Slack event (app mention, DM, assistant thread) may halt."""

    NO_VALID_INTEGRATION = "no_valid_integration"
    NO_VALID_ORGANIZATION = "no_valid_organization"
    IDENTITY_NOT_LINKED = "identity_not_linked"
    MISSING_EVENT_DATA = "missing_event_data"
    MISSING_MEMBERSHIP = "missing_membership"
    EMPTY_PROMPT = "empty_prompt"
