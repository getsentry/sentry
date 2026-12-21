from datetime import datetime
from typing import Any

from sentry.models.project import Project
from sentry.testutils.cases import APITestCase, BaseSpansTestCase, SpanTestCase
from sentry.utils import json

LLM_TOKENS = 100
LLM_INPUT_TOKENS = 70
LLM_OUTPUT_TOKENS = 30
LLM_COST = 0.001


class BaseAIConversationsTestCase(BaseSpansTestCase, SpanTestCase, APITestCase):
    """Base test class for AI conversations-related endpoint tests.

    Provides common utilities for creating AI span test data.
    """

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def store_ai_span(
        self,
        conversation_id: str,
        timestamp: datetime,
        conversation_title: str | None = None,
        op: str = "gen_ai.chat",
        description: str | None = None,
        status: str = "ok",
        operation_name: str | None = None,
        operation_type: str | None = None,
        tokens: int | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cache_read_tokens: int | None = None,
        cache_write_tokens: int | None = None,
        reasoning_tokens: int | None = None,
        cost: float | None = None,
        input_cost: float | None = None,
        output_cost: float | None = None,
        cache_read_cost: float | None = None,
        cache_write_cost: float | None = None,
        reasoning_cost: float | None = None,
        request_model: str | None = None,
        response_model: str | None = None,
        trace_id: str | None = None,
        agent_name: str | None = None,
        messages: object | None = None,
        response_text: str | None = None,
        tool_name: str | None = None,
        tool_result: str | None = None,
        tool_result_size: int | None = None,
        tool_output: str | None = None,
        embeddings_input: object | None = None,
        memory_store_id: str | None = None,
        memory_query_text: str | None = None,
        memory_record_id: str | None = None,
        memory_record_count: int | None = None,
        memory_records: object | None = None,
        user_id: str | None = None,
        user_email: str | None = None,
        user_username: str | None = None,
        user_ip: str | None = None,
        origin: str | None = None,
        input_messages: object | None = None,
        output_messages: object | None = None,
        system_instructions: object | None = None,
        tool_definitions: object | None = None,
        project: Project | None = None,
        store: bool = True,
    ) -> dict[str, Any]:
        """Create and store an AI span with the given attributes.

        Args:
            conversation_id: The gen_ai.conversation.id(old), and ai_conversation_id(new), attribute
            timestamp: The span start timestamp
            conversation_title: The gen_ai.conversation.title attribute
            op: The span operation (default: "gen_ai.chat")
            description: Span description
            status: Span status (default: "ok")
            operation_name: The gen_ai.operation.name attribute
            operation_type: The gen_ai.operation.type attribute
            tokens: Token count (gen_ai.usage.total_tokens)
            input_tokens: Input token count (gen_ai.usage.input_tokens)
            output_tokens: Output token count (gen_ai.usage.output_tokens)
            cache_read_tokens: Cache-read input token count
            cache_write_tokens: Cache-creation input token count
            reasoning_tokens: Reasoning output token count
            cost: Cost (gen_ai.cost.total_tokens)
            input_cost: Input token cost (gen_ai.cost.input_tokens)
            output_cost: Output token cost (gen_ai.cost.output_tokens)
            cache_read_cost: Cache-read input token cost
            cache_write_cost: Cache-creation input token cost
            reasoning_cost: Reasoning output token cost
            request_model: Requested model (gen_ai.request.model)
            response_model: Responding model (gen_ai.response.model)
            trace_id: The trace ID for the span
            agent_name: The gen_ai.agent.name attribute
            messages: The gen_ai.request.messages (will be JSON serialized)
            response_text: The gen_ai.response.text attribute
            tool_name: The gen_ai.tool.name attribute
            tool_result: The gen_ai.tool.call.result attribute
            tool_result_size: The gen_ai.tool.call.result.size attribute
            tool_output: The gen_ai.tool.output attribute
            embeddings_input: The gen_ai.embeddings.input attribute
            user_id: User ID (sentry.user.id)
            user_email: User email (sentry.user.email)
            user_username: User username (sentry.user.username)
            user_ip: User IP address (sentry.user.ip)
            input_messages: The gen_ai.input.messages (new format, will be JSON serialized)
            output_messages: The gen_ai.output.messages (new format, will be JSON serialized)
            system_instructions: The gen_ai.system_instructions attribute
            tool_definitions: The gen_ai.tool.definitions (new format, will be JSON serialized)
            project: The project to store the span under (default: self.project)

        Returns:
            The created span object
        """
        span_data: dict[str, Any] = {
            # deprecated in favour of `ai_conversation_id` down below.
            "gen_ai.conversation.id": conversation_id,
        }
        if conversation_title is not None:
            span_data["gen_ai.conversation.title"] = conversation_title
        if operation_name is not None:
            span_data["gen_ai.operation.name"] = operation_name
        if operation_type:
            span_data["gen_ai.operation.type"] = operation_type
        if tokens is not None:
            span_data["gen_ai.usage.total_tokens"] = tokens
        if input_tokens is not None:
            span_data["gen_ai.usage.input_tokens"] = input_tokens
        if output_tokens is not None:
            span_data["gen_ai.usage.output_tokens"] = output_tokens
        if cache_read_tokens is not None:
            span_data["gen_ai.usage.cache_read.input_tokens"] = cache_read_tokens
        if cache_write_tokens is not None:
            span_data["gen_ai.usage.cache_creation.input_tokens"] = cache_write_tokens
        if reasoning_tokens is not None:
            span_data["gen_ai.usage.reasoning.output_tokens"] = reasoning_tokens
        if cost is not None:
            span_data["gen_ai.cost.total_tokens"] = cost
        if input_cost is not None:
            span_data["gen_ai.cost.input_tokens"] = input_cost
        if output_cost is not None:
            span_data["gen_ai.cost.output_tokens"] = output_cost
        if cache_read_cost is not None:
            span_data["gen_ai.cost.cache_read.input_tokens"] = cache_read_cost
        if cache_write_cost is not None:
            span_data["gen_ai.cost.cache_creation.input_tokens"] = cache_write_cost
        if reasoning_cost is not None:
            span_data["gen_ai.cost.reasoning.output_tokens"] = reasoning_cost
        if request_model is not None:
            span_data["gen_ai.request.model"] = request_model
        if response_model is not None:
            span_data["gen_ai.response.model"] = response_model
        if agent_name is not None:
            span_data["gen_ai.agent.name"] = agent_name
        if messages is not None:
            # Serialize as JSON string since test infrastructure doesn't support list attributes
            span_data["gen_ai.request.messages"] = json.dumps(messages)
        if response_text is not None:
            span_data["gen_ai.response.text"] = response_text
        if tool_name is not None:
            span_data["gen_ai.tool.name"] = tool_name
        if tool_result is not None:
            span_data["gen_ai.tool.call.result"] = tool_result
        if tool_result_size is not None:
            span_data["gen_ai.tool.call.result.size"] = tool_result_size
        if tool_output is not None:
            span_data["gen_ai.tool.output"] = tool_output
        if embeddings_input is not None:
            span_data["gen_ai.embeddings.input"] = embeddings_input
        if memory_store_id is not None:
            span_data["gen_ai.memory.store.id"] = memory_store_id
        if memory_query_text is not None:
            span_data["gen_ai.memory.query.text"] = memory_query_text
        if memory_record_id is not None:
            span_data["gen_ai.memory.record.id"] = memory_record_id
        if memory_record_count is not None:
            span_data["gen_ai.memory.record.count"] = memory_record_count
        if memory_records is not None:
            span_data["gen_ai.memory.records"] = json.dumps(memory_records)
        # New format attributes
        if input_messages is not None:
            span_data["gen_ai.input.messages"] = json.dumps(input_messages)
        if output_messages is not None:
            span_data["gen_ai.output.messages"] = json.dumps(output_messages)
        if system_instructions is not None:
            span_data["gen_ai.system_instructions"] = system_instructions
        if tool_definitions is not None:
            span_data["gen_ai.tool.definitions"] = json.dumps(tool_definitions)
        # Store user data with sentry. prefix for EAP indexing
        if user_id is not None:
            span_data["sentry.user.id"] = user_id
        if user_email is not None:
            span_data["sentry.user.email"] = user_email
        if user_username is not None:
            span_data["sentry.user.username"] = user_username
        if user_ip is not None:
            span_data["sentry.user.ip"] = user_ip
        if origin is not None:
            span_data["sentry.origin"] = origin

        extra_data = {
            "description": description or "default",
            "sentry_tags": {"status": status, "op": op},
            "data": span_data,
            "ai_conversation_id": conversation_id,
        }
        if trace_id:
            extra_data["trace_id"] = trace_id

        span = self.create_span(
            extra_data,
            project=project,
            start_ts=timestamp,
        )
        if store:
            self.store_spans([span])
        return span
