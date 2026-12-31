"""Processors turn the spans a dataset loaded into the events a classifier model sees.

A processor gets the loaded spans, oldest first, each keyed by span column, and returns the events
to classify, oldest first. It runs before the input is cut to MAX_INPUT_CHARS, so the events it
drops leave room for the rest. Processors must be pure: no queries or I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from sentry.ai_monitoring.message_normalizer import normalize_to_messages, stringify_message_content

if TYPE_CHECKING:
    from sentry.telemetry_classifiers.types import Event

type Processor = Callable[[Sequence[Event]], list[Event]]

# Message span attributes and the role assumed when a message doesn't name one.
MESSAGE_ATTRIBUTES = {"gen_ai.input.messages": "user", "gen_ai.output.messages": "assistant"}
# Longer messages are cut, so one message can't use up the classifier model's input limit.
MAX_MESSAGE_CHARS = 4_000
# Span columns that describe a tool call to the classifier model, and their event keys.
TOOL_CALL_FIELDS = {
    "gen_ai.tool.name": "tool",
    "span.status": "status",
    "gen_ai.tool.call.arguments": "arguments",
    "gen_ai.tool.call.result": "result",
}
# Tool arguments and results are cut shorter than messages, so more calls fit the input limit.
MAX_TOOL_FIELD_CHARS = 250


def messages(spans: Sequence[Event]) -> list[Event]:
    """Turn spans into one event per distinct message, of any role.

    Each LLM span repeats the history before it, so a message is kept only the first time it
    appears.
    """
    events: list[Event] = []
    seen: set[tuple[str, str]] = set()
    for span in spans:
        for attribute, default_role in MESSAGE_ATTRIBUTES.items():
            for message in normalize_to_messages(span.get(attribute), default_role) or []:
                role = message["role"]
                content = stringify_message_content(message["content"])
                if not content or not content.strip() or (role, content) in seen:
                    continue
                seen.add((role, content))
                events.append({"role": role, "content": content[:MAX_MESSAGE_CHARS]})
    return events


def user_and_assistant_messages(spans: Sequence[Event]) -> list[Event]:
    """Like ``messages``, keeping only user and assistant messages."""
    return [message for message in messages(spans) if message["role"] in ("user", "assistant")]


def user_visible_messages(spans: Sequence[Event]) -> list[Event]:
    """Like ``user_and_assistant_messages``, without LLM calls made directly by a tool.

    The agent reads those replies, but the user never does.
    """
    # Spans that start in the same second can be out of order, so collect every tool ID first.
    tool_ids = {span["span_id"] for span in spans if span.get("gen_ai.operation.type") == "tool"}
    visible = [span for span in spans if span.get("parent_span") not in tool_ids]
    return user_and_assistant_messages(visible)


def tool_calls(spans: Sequence[Event]) -> list[Event]:
    """Turn tool spans into one event per tool call.

    Calls made directly by another tool are left out, because both can report the same failure.
    """
    tools = [span for span in spans if span.get("gen_ai.operation.type") == "tool"]
    tool_span_ids = {span.get("span_id") for span in tools}
    return [
        {
            "type": "tool_call",
            **{
                key: (span.get(column) or "")[:MAX_TOOL_FIELD_CHARS]
                for column, key in TOOL_CALL_FIELDS.items()
            },
        }
        for span in tools
        if span.get("parent_span") not in tool_span_ids
    ]
