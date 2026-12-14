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
# Span columns that describe a span to the classifier model, by public alias and event key.
SPAN_SUMMARY_FIELDS = {
    "span.op": "op",
    "span.description": "description",
    "span.status": "status",
    "span.duration": "duration_ms",
}
# Longer descriptions are cut, so one span can't use up the classifier model's input limit.
MAX_DESCRIPTION_CHARS = 1_000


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


def span_summaries(spans: Sequence[Event]) -> list[Event]:
    """Describe each span by its op, description, status and duration, leaving out empty ones."""
    events: list[Event] = []
    for span in spans:
        event: Event = {
            key: value
            for column, key in SPAN_SUMMARY_FIELDS.items()
            if (value := span.get(column)) not in (None, "")
        }
        if isinstance(description := event.get("description"), str):
            event["description"] = description[:MAX_DESCRIPTION_CHARS]
        events.append(event)
    return events
