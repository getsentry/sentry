from collections.abc import Iterable, Mapping

from sentry_conventions.attributes import ATTRIBUTE_NAMES

from sentry.models.project import Project
from sentry.signals import first_ai_agent_span_received, first_ai_conversation_received
from sentry.utils.attributes import get_attribute_value
from sentry.utils.projectflags import set_project_flag_and_signal

AGENT_OPERATION_TYPE = "agent"


def record_ai_project_flags(
    project: Project, span_attributes: Iterable[Mapping[str, object]]
) -> None:
    """
    Set the flags the Agent Monitoring UI uses to tell LLM-only projects from agent projects.

    Accepts span attributes in any shape `get_attribute_value` reads: the `data` of a
    transaction span, or `span.attributes` from the spans consumer.
    """
    has_agent_span = bool(project.flags.has_ai_agent_spans)
    has_conversation = bool(project.flags.has_ai_conversations)
    for attributes in span_attributes:
        if has_agent_span and has_conversation:
            break
        operation_type = get_attribute_value(attributes, ATTRIBUTE_NAMES.GEN_AI_OPERATION_TYPE)
        has_agent_span = has_agent_span or operation_type == AGENT_OPERATION_TYPE
        conversation_id = get_attribute_value(attributes, ATTRIBUTE_NAMES.GEN_AI_CONVERSATION_ID)
        has_conversation = has_conversation or bool(str(conversation_id or "").strip())

    if has_agent_span:
        set_project_flag_and_signal(project, "has_ai_agent_spans", first_ai_agent_span_received)
    if has_conversation:
        set_project_flag_and_signal(project, "has_ai_conversations", first_ai_conversation_received)
