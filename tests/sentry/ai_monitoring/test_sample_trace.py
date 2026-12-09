from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from sentry_kafka_schemas.schema_types.ingest_spans_v1 import SpanEvent

from sentry.ai_monitoring.sample_trace import (
    AGENT_NAME,
    SAMPLE_MODELS,
    build_sample_ai_trace,
    process_sample_ai_trace,
)
from sentry.spans.consumers.process_segments.types import attribute_value
from sentry.testutils.cases import APITestCase, SnubaTestCase, SpanTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time


def _spans_by_op(spans: list[SpanEvent], op: str) -> list[SpanEvent]:
    return [span for span in spans if attribute_value(span, "sentry.op") == op]


class BuildSampleAITraceTest(TestCase):
    def test_builds_agent_run_with_tool_calls(self) -> None:
        end = before_now(minutes=1)
        trace = build_sample_ai_trace(self.project, end=end, city="Vienna", seed=1)
        spans = trace.spans

        assert [span["is_segment"] for span in spans].count(True) == 1
        assert {span["trace_id"] for span in spans} == {trace.trace_id}
        assert max(span["end_timestamp"] for span in spans) == pytest.approx(
            end.timestamp(), abs=1e-6
        )

        span_ids = {span["span_id"] for span in spans}
        assert all(span["parent_span_id"] in span_ids for span in spans if not span["is_segment"])

        (agent,) = _spans_by_op(spans, "gen_ai.invoke_agent")
        chats = _spans_by_op(spans, "gen_ai.chat")
        tools = _spans_by_op(spans, "gen_ai.execute_tool")
        assert len(chats) == 3
        assert [attribute_value(tool, "gen_ai.tool.name") for tool in tools] == [
            "get_coordinates",
            "get_current_weather",
        ]
        assert all(span["parent_span_id"] == agent["span_id"] for span in chats + tools)
        assert len(_spans_by_op(spans, "http.client")) == 2

        for span in [agent, *chats, *tools]:
            assert attribute_value(span, "gen_ai.conversation.id") == trace.conversation_id
        assert "Vienna" in attribute_value(chats[0], "gen_ai.input.messages")
        assert "Vienna" in attribute_value(chats[-1], "gen_ai.output.messages")

    def test_costs_follow_model_prices(self) -> None:
        trace = build_sample_ai_trace(self.project, end=before_now(), model="gpt-4.1", seed=2)
        prices = SAMPLE_MODELS["gpt-4.1"]

        chats = _spans_by_op(trace.spans, "gen_ai.chat")
        for chat in chats:
            input_tokens = attribute_value(chat, "gen_ai.usage.input_tokens")
            cached_tokens = attribute_value(chat, "gen_ai.usage.cache_read.input_tokens")
            output_tokens = attribute_value(chat, "gen_ai.usage.output_tokens")
            expected = (
                (input_tokens - cached_tokens) * prices.input_per_token
                + cached_tokens * prices.input_cached_per_token
                + output_tokens * prices.output_per_token
            )
            assert attribute_value(chat, "gen_ai.operation.type") == "ai_client"
            assert attribute_value(chat, "gen_ai.cost.total_tokens") == pytest.approx(expected)

        # Later calls resend the earlier prompt, so the provider serves part of it from cache.
        assert attribute_value(chats[0], "gen_ai.usage.cache_read.input_tokens") == 0
        assert attribute_value(chats[1], "gen_ai.usage.cache_read.input_tokens") > 0

        (agent,) = _spans_by_op(trace.spans, "gen_ai.invoke_agent")
        assert attribute_value(agent, "gen_ai.cost.total_tokens") == pytest.approx(
            sum(attribute_value(chat, "gen_ai.cost.total_tokens") for chat in chats)
        )

    def test_tool_error_retries_weather_lookup(self) -> None:
        trace = build_sample_ai_trace(self.project, end=before_now(), tool_error=True, seed=3)

        tools = _spans_by_op(trace.spans, "gen_ai.execute_tool")
        assert [tool["status"] for tool in tools] == ["ok", "internal_error", "ok"]
        assert len(_spans_by_op(trace.spans, "gen_ai.chat")) == 4

    def test_rejects_unknown_model(self) -> None:
        with pytest.raises(ValueError):
            build_sample_ai_trace(self.project, end=before_now(), model="unknown")

    def test_segment_pipeline_enriches_spans(self) -> None:
        trace = build_sample_ai_trace(self.project, end=before_now(), seed=4)
        items = process_sample_ai_trace(trace.spans)

        assert len(items) == len(trace.spans)
        for item in items:
            attributes = item.attributes
            assert attributes["sentry.segment.name"].string_value == "POST /api/chat"
            assert attributes["sentry.release"].string_value == "weather-agent@1.4.2"
            if attributes["sentry.op"].string_value.startswith("gen_ai."):
                assert attributes["gen_ai.agent.name"].string_value == AGENT_NAME

        self.project.refresh_from_db()
        assert self.project.flags.has_insights_agent_monitoring


class SampleAITraceConversationTest(APITestCase, SnubaTestCase, SpanTestCase):
    def test_conversation_aggregates(self) -> None:
        self.login_as(user=self.user)
        now = before_now()
        with freeze_time(now):
            trace = build_sample_ai_trace(
                self.project, end=now - timedelta(minutes=5), tool_error=True, seed=5
            )
            self.store_eap_items(process_sample_ai_trace(trace.spans))

            response = self.client.get(
                reverse(
                    "sentry-api-0-organization-ai-conversations",
                    kwargs={"organization_id_or_slug": self.organization.slug},
                ),
                {"project": [self.project.id], "statsPeriod": "1h"},
                format="json",
            )
        assert response.status_code == 200, response.data
        (conversation,) = response.data
        chats = _spans_by_op(trace.spans, "gen_ai.chat")

        assert conversation["conversationId"] == trace.conversation_id
        assert conversation["llmCalls"] == 4
        assert conversation["toolCalls"] == 3
        assert conversation["toolErrors"] == 1
        assert conversation["toolNames"] == ["get_coordinates", "get_current_weather"]
        assert conversation["totalCost"] == pytest.approx(
            sum(attribute_value(chat, "gen_ai.cost.total_tokens") for chat in chats)
        )
        assert conversation["traceIds"] == [trace.trace_id]
        assert conversation["flow"] == [AGENT_NAME]
        assert conversation["firstInput"] == "What's the weather in Vienna?"
        assert "Vienna" in conversation["lastOutput"]
        assert conversation["user"]["email"] == "user@example.com"


class CreateSampleAITraceCommandTest(TestCase):
    def run_command(self, *args: str) -> str:
        out = StringIO()
        call_command("create_sample_ai_trace", "--project", str(self.project.id), *args, stdout=out)
        return out.getvalue()

    @patch("sentry.ai_monitoring.sample_trace.store_sample_ai_trace", return_value=10)
    def test_stores_requested_traces(self, store: MagicMock) -> None:
        output = self.run_command("--count", "3", "--model", "claude-sonnet-4-5")

        assert store.call_count == 3
        stored: list[list[SpanEvent]] = [call.args[0] for call in store.call_args_list]
        cities = [
            attribute_value(
                _spans_by_op(spans, "gen_ai.execute_tool")[0], "gen_ai.tool.call.arguments"
            )
            for spans in stored
        ]
        assert cities == ['{"city":"Vienna"}', '{"city":"Amsterdam"}', '{"city":"Berlin"}']
        assert output.count("Trace created (10 spans") == 3
        assert "/explore/agents/conversations/conv_" in output
        assert f"/insights/ai-agents/?project={self.project.id}" in output

    @patch("sentry.ai_monitoring.sample_trace.store_sample_ai_trace", return_value=10)
    def test_rejects_invalid_count(self, store: MagicMock) -> None:
        with pytest.raises(CommandError):
            self.run_command("--count", "0")
        assert not store.called
