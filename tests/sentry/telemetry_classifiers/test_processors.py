from unittest.mock import patch

from sentry.telemetry_classifiers.processors import (
    messages,
    tool_calls,
    user_and_assistant_messages,
    user_visible_messages,
)
from sentry.telemetry_classifiers.types import Event
from sentry.utils import json

SYSTEM = {"role": "system", "content": "You are a support agent."}
USER = {"role": "user", "content": "Refund order 123"}
TOOL = {"role": "tool", "content": "ERROR 500: payment gateway timeout"}
ASSISTANT = {"role": "assistant", "content": "Your refund is done."}


def message_span(input_messages: list[Event], output_messages: list[Event]) -> Event:
    return {
        "gen_ai.input.messages": json.dumps(input_messages),
        "gen_ai.output.messages": json.dumps(output_messages),
    }


# Each LLM span repeats the history before it.
SPANS = [
    message_span([SYSTEM, USER], [TOOL]),
    message_span([SYSTEM, USER, TOOL], [ASSISTANT]),
    {"gen_ai.input.messages": None, "gen_ai.output.messages": None},
]


def test_messages_keeps_each_distinct_message_once() -> None:
    assert messages(SPANS) == [SYSTEM, USER, TOOL, ASSISTANT]


def test_messages_skips_blank_messages_and_cuts_long_ones() -> None:
    spans = [
        message_span([{"role": "user", "content": " "}, {"role": "user", "content": "x" * 20}], [])
    ]

    with patch("sentry.telemetry_classifiers.processors.MAX_MESSAGE_CHARS", 10):
        assert messages(spans) == [{"role": "user", "content": "x" * 10}]


def test_user_and_assistant_messages_drops_other_roles() -> None:
    assert user_and_assistant_messages(SPANS) == [USER, ASSISTANT]


def test_user_visible_messages_drops_llm_calls_made_by_a_tool() -> None:
    lookup = message_span(
        [{"role": "user", "content": "refund policy"}],
        [{"role": "assistant", "content": "Refunds take 5 days."}],
    )
    spans = [
        {**SPANS[0], "span_id": "llm", "parent_span": "agent"},
        {"gen_ai.operation.type": "tool", "span_id": "search", "parent_span": "agent"},
        {**lookup, "span_id": "nested", "parent_span": "search"},
        {**SPANS[1], "span_id": "reply", "parent_span": "agent"},
    ]

    assert user_visible_messages(spans) == [USER, ASSISTANT]


def test_tool_calls_keeps_repeated_calls_and_drops_nested_ones() -> None:
    call = {
        "gen_ai.operation.type": "tool",
        "gen_ai.tool.name": "run_query",
        "span.status": "ok",
        "gen_ai.tool.call.arguments": None,
        "gen_ai.tool.call.result": "Error: timeout",
    }
    spans = [
        {**SPANS[0], "span_id": "agent"},
        {**call, "span_id": "first", "parent_span": "agent"},
        {**call, "span_id": "nested", "parent_span": "first"},
        {**call, "span_id": "second", "parent_span": "agent"},
    ]

    with patch("sentry.telemetry_classifiers.processors.MAX_TOOL_FIELD_CHARS", 9):
        events = tool_calls(spans)

    event = {
        "type": "tool_call",
        "tool": "run_query",
        "status": "ok",
        "arguments": "",
        "result": "Error: ti",
    }
    assert events == [event, event]
