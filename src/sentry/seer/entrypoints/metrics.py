from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sentry.integrations.types import EventLifecycleOutcome
from sentry.integrations.utils.metrics import EventLifecycleMetric


class SeerOperatorInteractionType(StrEnum):
    OPERATOR_TRIGGER_AUTOFIX = "trigger_autofix"
    OPERATOR_TRIGGER_HANDOFF = "trigger_handoff"
    OPERATOR_TRIGGER_AGENT = "trigger_agent"
    OPERATOR_PROCESS_AUTOFIX_UPDATE = "process_autofix_update"
    OPERATOR_CACHE_POPULATE_PRE_AUTOFIX = "cache_populate_pre_autofix"
    OPERATOR_CACHE_POPULATE_POST_AUTOFIX = "cache_populate_post_autofix"
    OPERATOR_CACHE_GET = "cache_get"
    OPERATOR_CACHE_MIGRATE = "cache_migrate"
    ENTRYPOINT_ON_TRIGGER_AUTOFIX_ERROR = "entrypoint_on_trigger_autofix_error"
    ENTRYPOINT_ON_TRIGGER_AUTOFIX_OUT_OF_CREDITS = "entrypoint_on_trigger_autofix_out_of_credits"
    ENTRYPOINT_ON_TRIGGER_AUTOFIX_SUCCESS = "entrypoint_on_trigger_autofix_success"
    ENTRYPOINT_ON_TRIGGER_AUTOFIX_ALREADY_EXISTS = "entrypoint_on_trigger_autofix_already_exists"
    ENTRYPOINT_ON_TRIGGER_HANDOFF_ERROR = "entrypoint_on_trigger_handoff_error"
    ENTRYPOINT_ON_TRIGGER_HANDOFF_SUCCESS = "entrypoint_on_trigger_handoff_success"
    ENTRYPOINT_ON_TRIGGER_HANDOFF_ALREADY_EXISTS = "entrypoint_on_trigger_handoff_already_exists"
    ENTRYPOINT_CREATE_AUTOFIX_CACHE_PAYLOAD = "entrypoint_create_autofix_cache_payload"
    ENTRYPOINT_ON_AUTOFIX_UPDATE = "entrypoint_on_autofix_update"
    ENTRYPOINT_ON_TRIGGER_AGENT = "entrypoint_on_trigger_agent"
    ENTRYPOINT_CREATE_AGENT_CACHE_PAYLOAD = "entrypoint_create_agent_cache_payload"
    ENTRYPOINT_ON_AGENT_UPDATE = "entrypoint_on_agent_update"
    OPERATOR_PROCESS_AGENT_COMPLETION = "process_agent_completion"
    OPERATOR_CACHE_SET_AGENT = "cache_set_agent"
    OPERATOR_CACHE_GET_AGENT = "cache_get_agent"
    OPERATOR_CACHE_SET_PENDING_MENTION = "cache_set_pending_mention"
    OPERATOR_CACHE_POP_PENDING_MENTION = "cache_pop_pending_mention"
    OPERATOR_TRIGGER_INVESTIGATION = "trigger_investigation"
    OPERATOR_CACHE_SET_INVESTIGATION = "cache_set_investigation"
    OPERATOR_CACHE_GET_INVESTIGATION = "cache_get_investigation"
    ENTRYPOINT_ON_TRIGGER_INVESTIGATION = "entrypoint_on_trigger_investigation"
    ENTRYPOINT_CREATE_INVESTIGATION_CACHE_PAYLOAD = "entrypoint_create_investigation_cache_payload"
    OPERATOR_PROCESS_INVESTIGATION_UPDATE = "process_investigation_update"
    ENTRYPOINT_ON_INVESTIGATION_UPDATE = "entrypoint_on_investigation_update"


@dataclass
class SeerOperatorEventLifecycleMetric(EventLifecycleMetric):
    interaction_type: SeerOperatorInteractionType
    entrypoint_key: str | None = None  # SeerEntrypointKey, but the registry is typed as a str

    def get_metric_key(self, outcome: EventLifecycleOutcome) -> str:
        tokens = ("seer", "operator", self.interaction_type, str(outcome))
        return ".".join(tokens)

    def get_metric_tags(self) -> Mapping[str, str]:
        tags = {"interaction_type": str(self.interaction_type)}
        if self.entrypoint_key:
            tags["entrypoint_key"] = str(self.entrypoint_key)
        return tags


class SlackEntrypointInteractionType(StrEnum):
    SEND_THREAD_UPDATE = "send_thread_update"
    EDIT_THREAD_MESSAGE = "edit_thread_message"
    PROCESS_THREAD_UPDATE = "process_thread_update"
    SCHEDULE_ALL_THREAD_UPDATES = "schedule_all_thread_updates"
    UPDATE_EXISTING_MESSAGE = "update_existing_message"
    PROCESS_MENTION = "process_mention"
    PROCESS_REACTION = "process_reaction"
    UPDATE_INVESTIGATION_STATUS = "update_investigation_status"
    SEND_INVESTIGATION_STARTED = "send_investigation_started"
    SEND_INVESTIGATION_CONCLUSION = "send_investigation_conclusion"
    ANNOUNCE_INVESTIGATION = "announce_investigation"
    UPDATE_INVESTIGATION_WORK_OBJECT = "update_investigation_work_object"
    SEND_INVESTIGATION_NEXT_STEPS = "send_investigation_next_steps"
    FINISH_INVESTIGATION_ANNOUNCEMENT = "finish_investigation_announcement"


@dataclass
class SlackEntrypointEventLifecycleMetric(EventLifecycleMetric):
    interaction_type: SlackEntrypointInteractionType
    integration_id: int | None
    organization_id: int

    def get_extras(self) -> Mapping[str, Any]:
        return {
            "integration_id": self.integration_id,
            "organization_id": self.organization_id,
        }

    def get_metric_key(self, outcome: EventLifecycleOutcome) -> str:
        tokens = ("seer", "entrypoint", "slack", self.interaction_type, str(outcome))
        return ".".join(tokens)

    def get_metric_tags(self) -> Mapping[str, str]:
        return {"interaction_type": str(self.interaction_type)}
