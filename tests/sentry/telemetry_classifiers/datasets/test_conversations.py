from datetime import datetime, timedelta
from unittest.mock import ANY, patch

from django.utils import timezone

from sentry.telemetry_classifiers.datasets.conversations import (
    EVENT_COLUMNS,
    SESSION_ID,
    ConversationDataset,
)
from sentry.telemetry_classifiers.types import TelemetryInput
from sentry.testutils.cases import TestCase
from sentry.utils import json
from tests.sentry.api.endpoints.test_organization_ai_conversations_base import (
    BaseAIConversationsTestCase,
)

DATASET = ConversationDataset()


class SelectConversationsTest(BaseAIConversationsTestCase):
    def setUp(self) -> None:
        super().setUp()
        # The window when cooldowns end, and the window of last spans that puts them there.
        self.end = timezone.now().replace(second=0, microsecond=0)
        self.start = self.end - timedelta(minutes=5)
        self.last_span_end = self.end - ConversationDataset.cooldown
        self.last_span_start = self.start - ConversationDataset.cooldown

    def store_conversation_span(
        self, conversation_id: str, timestamp: datetime, agent_name: str | None = None
    ) -> None:
        self.store_ai_span(
            conversation_id, timestamp, operation_type="ai_client", agent_name=agent_name
        )

    def select(self, filter_query: str = "", limit: int = 100) -> list[str]:
        return DATASET.select(self.project, filter_query, self.start, self.end, limit, 0)

    def test_selects_conversations_that_became_inactive_in_window(self) -> None:
        self.store_conversation_span("inactive", self.last_span_end - timedelta(minutes=2))
        self.store_conversation_span("still-active", self.last_span_end - timedelta(minutes=2))
        self.store_conversation_span("still-active", self.last_span_end + timedelta(minutes=10))
        self.store_conversation_span("in-cooldown", self.end - timedelta(minutes=10))
        self.store_conversation_span(
            "inactive-earlier", self.last_span_start - timedelta(minutes=1)
        )

        assert self.select() == ["inactive"]

    def test_filter_matches_spans_from_before_the_window(self) -> None:
        self.store_conversation_span(
            "researcher", self.last_span_start - timedelta(days=2), agent_name="researcher"
        )
        self.store_conversation_span("researcher", self.last_span_end - timedelta(minutes=2))
        self.store_conversation_span(
            "writer", self.last_span_start - timedelta(days=2), agent_name="writer"
        )
        self.store_conversation_span("writer", self.last_span_end - timedelta(minutes=2))

        assert self.select("gen_ai.agent.name:researcher") == ["researcher"]

    def test_limit_keeps_the_newest(self) -> None:
        self.store_conversation_span("oldest", self.last_span_end - timedelta(minutes=3))
        self.store_conversation_span("newest", self.last_span_end - timedelta(minutes=2))

        assert self.select(limit=1) == ["newest"]

    def test_pages_with_offset(self) -> None:
        self.store_conversation_span("oldest", self.last_span_end - timedelta(minutes=3))
        self.store_conversation_span("newest", self.last_span_end - timedelta(minutes=2))

        assert DATASET.select(self.project, "", self.start, self.end, 1, 1) == ["oldest"]

    def test_limit_applies_after_the_filter(self) -> None:
        self.store_conversation_span(
            "writer", self.last_span_end - timedelta(minutes=3), agent_name="writer"
        )
        self.store_conversation_span(
            "researcher", self.last_span_end - timedelta(minutes=2), agent_name="researcher"
        )

        assert self.select("gen_ai.agent.name:researcher", limit=1) == ["researcher"]


class LoadConversationTest(BaseAIConversationsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.start = timezone.now().replace(microsecond=0) - timedelta(minutes=30)

    def test_loads_message_and_tool_spans_oldest_first(self) -> None:
        first_input = [{"role": "user", "content": "Use PostgreSQL."}]
        first_output = [{"role": "assistant", "content": "Here is MySQL."}]
        second_input = [{"role": "user", "content": "I said PostgreSQL!"}]
        first = self.store_ai_span(
            "conversation",
            self.start,
            operation_type="ai_client",
            trace_id="1" * 32,
            input_messages=first_input,
            output_messages=first_output,
        )
        second = self.store_ai_span(
            "conversation",
            self.start + timedelta(seconds=5),
            operation_type="ai_client",
            trace_id="2" * 32,
            input_messages=second_input,
        )
        tool = self.store_ai_span(
            "conversation",
            self.start + timedelta(seconds=10),
            operation_type="tool",
            status="internal_error",
            trace_id="2" * 32,
            tool_name="run_query",
            tool_result="Error: timeout",
        )
        self.store_ai_span(
            "conversation", self.start + timedelta(seconds=15), operation_type="ai_client"
        )

        assert DATASET.load(self.project, "conversation") == TelemetryInput(
            events=[
                {
                    **dict.fromkeys(EVENT_COLUMNS),
                    "span_id": first["span_id"],
                    "parent_span": first["parent_span_id"],
                    "timestamp": ANY,
                    "gen_ai.operation.type": "ai_client",
                    "span.status": "ok",
                    "gen_ai.input.messages": json.dumps(first_input),
                    "gen_ai.output.messages": json.dumps(first_output),
                },
                {
                    **dict.fromkeys(EVENT_COLUMNS),
                    "span_id": second["span_id"],
                    "parent_span": second["parent_span_id"],
                    "timestamp": ANY,
                    "gen_ai.operation.type": "ai_client",
                    "span.status": "ok",
                    "gen_ai.input.messages": json.dumps(second_input),
                },
                {
                    **dict.fromkeys(EVENT_COLUMNS),
                    "span_id": tool["span_id"],
                    "parent_span": tool["parent_span_id"],
                    "timestamp": ANY,
                    "gen_ai.operation.type": "tool",
                    "span.status": "internal_error",
                    "gen_ai.tool.name": "run_query",
                    "gen_ai.tool.call.result": "Error: timeout",
                },
            ],
            truncated=False,
            trace_id="2" * 32,
            timestamp=self.start + timedelta(seconds=10),
            client_sample_rate=1.0,
            conversation_id="conversation",
            copied_attributes={},
        )

    def test_keeps_newest_spans(self) -> None:
        for index, content in enumerate(["oldest", "older", "newest"]):
            self.store_ai_span(
                "conversation",
                self.start + timedelta(seconds=index),
                operation_type="ai_client",
                input_messages=[{"role": "user", "content": content}],
            )

        with (
            patch("sentry.telemetry_classifiers.datasets.conversations.MAX_SPANS", 2),
            patch("sentry.telemetry_classifiers.datasets.conversations.metrics.incr") as incr,
        ):
            loaded = DATASET.load(self.project, "conversation")

        assert loaded is not None
        assert [event["gen_ai.input.messages"] for event in loaded.events] == [
            json.dumps([{"role": "user", "content": "older"}]),
            json.dumps([{"role": "user", "content": "newest"}]),
        ]
        assert loaded.truncated
        incr.assert_called_once_with(
            "telemetry_classifiers.load.truncated", tags={"dataset": "conversation"}
        )

    def test_copies_attributes_from_newest_span(self) -> None:
        for index, name in enumerate(["older", "newest"]):
            span = self.store_ai_span(
                "conversation",
                self.start + timedelta(seconds=index),
                operation_type="ai_client",
                input_messages=[{"role": "user", "content": name}],
                user_id=f"{name}-id",
                user_email=f"{name}@example.com",
                user_username=f"{name}-username",
                user_ip="127.0.0.1",
                store=False,
            )
            span["sentry_tags"]["environment"] = f"{name}-environment"
            span["sentry_tags"]["release"] = f"{name}-release"
            span["sentry_tags"]["user"] = f"id:{name}-id"
            self.store_spans([span])

        loaded = DATASET.load(self.project, "conversation")

        assert loaded is not None
        assert loaded.copied_attributes == {
            "sentry.environment": "newest-environment",
            "sentry.release": "newest-release",
            "sentry.user": "id:newest-id",
            "sentry.user.id": "newest-id",
            "sentry.user.email": "newest@example.com",
            "sentry.user.username": "newest-username",
            "sentry.user.ip": "127.0.0.1",
        }

    def test_returns_none_without_message_or_tool_spans(self) -> None:
        self.store_ai_span("conversation", self.start, operation_type="ai_client")

        assert DATASET.load(self.project, "conversation") is None


class LoadConversationSessionIdTest(TestCase):
    """The span query is mocked, so these don't need Snuba."""

    def _load(self, newest: dict[str, object]) -> TelemetryInput | None:
        row = {
            "timestamp": "2026-12-21T12:00:00+00:00",
            "trace": "1" * 32,
            "client_sample_rate": 1.0,
            **newest,
        }
        with patch(
            "sentry.telemetry_classifiers.datasets.conversations.Spans.run_table_query",
            return_value={"data": [row]},
        ) as run_table_query:
            loaded = DATASET.load(self.project, "conversation")
        kwargs = run_table_query.call_args.kwargs
        assert SESSION_ID in kwargs["selected_columns"]
        assert SESSION_ID in kwargs["config"].fields_acl.attributes
        return loaded

    def test_takes_session_id_from_newest_span(self) -> None:
        loaded = self._load({SESSION_ID: "6361289d-8b9b-49eb-ad8e-3dd10d34df7f"})

        assert loaded is not None
        assert loaded.session_id == "6361289d-8b9b-49eb-ad8e-3dd10d34df7f"

    def test_session_id_is_none_without_one(self) -> None:
        loaded = self._load({SESSION_ID: ""})

        assert loaded is not None
        assert loaded.session_id is None
