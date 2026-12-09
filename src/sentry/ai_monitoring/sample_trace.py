"""
Builds and stores a realistic AI agent trace for local development.

The trace models a small tool-calling agent answering "What's the weather in <city>?":

    POST /api/chat                                   http.server (segment)
    └── invoke_agent Weather Agent                   gen_ai.invoke_agent
        ├── chat <model>                             gen_ai.chat -> calls get_coordinates
        ├── execute_tool get_coordinates             gen_ai.execute_tool
        │   └── GET https://geocoding-api.open-meteo.com/v1/search
        ├── chat <model>                             gen_ai.chat -> calls get_current_weather
        ├── execute_tool get_current_weather         gen_ai.execute_tool
        │   └── GET https://api.open-meteo.com/v1/forecast
        └── chat <model>                             gen_ai.chat -> final answer

Spans are built in the shape that Relay writes to the ``ingest-spans`` topic, then run
through the real segment pipeline (``process_segment``) and produced to ``snuba-items``,
the same path the ``process-segments`` consumer takes. Only Relay is skipped, so
``_normalize_ai_attributes`` derives the AI attributes Relay would add.
"""

from __future__ import annotations

import random
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from arroyo import Topic as ArroyoTopic
from arroyo.backends.kafka import KafkaPayload
from sentry_conventions.attributes import ATTRIBUTE_NAMES
from sentry_kafka_schemas.schema_types.ingest_spans_v1 import SpanEvent
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem

from sentry.conf.types.kafka_definition import Topic
from sentry.models.project import Project
from sentry.relay.config.ai_model_costs import ai_model_metadata_config
from sentry.spans.consumers.process_segments.convert import convert_span_to_item
from sentry.spans.consumers.process_segments.message import process_segment
from sentry.spans.consumers.process_segments.types import Attribute, Attributes
from sentry.utils import json
from sentry.utils.arroyo_producer import get_arroyo_producer
from sentry.utils.kafka_config import get_topic_definition

AGENT_NAME = "Weather Agent"
DEFAULT_CITY = "Vienna"
DEFAULT_MODEL = "gpt-4o-mini"
SAMPLE_RELEASE = "weather-agent@1.4.2"
SAMPLE_ENVIRONMENT = "production"


@dataclass(frozen=True)
class SampleModel:
    provider: str
    origin: str
    input_per_token: float
    output_per_token: float
    input_cached_per_token: float
    context_size: int


# Fallback list prices in USD per token, used when the model metadata cache that
# `fetch_ai_model_metadata` fills is empty, as it usually is in local development.
SAMPLE_MODELS: Mapping[str, SampleModel] = {
    "gpt-4o-mini": SampleModel(
        provider="openai",
        origin="auto.ai.openai_agents",
        input_per_token=0.15e-6,
        output_per_token=0.6e-6,
        input_cached_per_token=0.075e-6,
        context_size=128_000,
    ),
    "gpt-4.1": SampleModel(
        provider="openai",
        origin="auto.ai.openai_agents",
        input_per_token=2e-6,
        output_per_token=8e-6,
        input_cached_per_token=0.5e-6,
        context_size=1_047_576,
    ),
    "claude-sonnet-4-5": SampleModel(
        provider="anthropic",
        origin="auto.ai.anthropic",
        input_per_token=3e-6,
        output_per_token=15e-6,
        input_cached_per_token=0.3e-6,
        context_size=200_000,
    ),
}

CITY_COORDINATES: Mapping[str, tuple[float, float, str, str]] = {
    "Vienna": (48.2085, 16.3721, "Austria", "Europe/Vienna"),
    "Amsterdam": (52.374, 4.8897, "Netherlands", "Europe/Amsterdam"),
    "Berlin": (52.5244, 13.4105, "Germany", "Europe/Berlin"),
    "San Francisco": (37.7749, -122.4194, "United States", "America/Los_Angeles"),
    "Toronto": (43.7064, -79.3986, "Canada", "America/Toronto"),
    "Tokyo": (35.6895, 139.6917, "Japan", "Asia/Tokyo"),
}

WEATHER_CONDITIONS = ("Clear sky", "Partly cloudy", "Overcast", "Light rain", "Fog", "Snow")

SYSTEM_PROMPT = (
    "You are a friendly weather assistant. Always look up the coordinates of a city "
    "before fetching its weather. Answer in one or two short sentences and use the "
    "units the user asked for, defaulting to Celsius."
)

TOOL_DESCRIPTIONS: Mapping[str, str] = {
    "get_coordinates": "Look up the latitude and longitude of a city.",
    "get_current_weather": "Get the current weather at a location.",
}

TOOL_DEFINITIONS: list[dict[str, object]] = [
    {
        "type": "function",
        "name": "get_coordinates",
        "description": TOOL_DESCRIPTIONS["get_coordinates"],
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
    },
    {
        "type": "function",
        "name": "get_current_weather",
        "description": TOOL_DESCRIPTIONS["get_current_weather"],
        "parameters": {
            "type": "object",
            "properties": {
                "latitude": {"type": "number"},
                "longitude": {"type": "number"},
                "unit": {"type": "string", "enum": ["celsius", "fahrenheit"]},
            },
            "required": ["latitude", "longitude"],
        },
    },
]

# Tokens taken by the system prompt and the tool definitions, which every call resends.
PROMPT_OVERHEAD_TOKENS = 1_180
# OpenAI only caches prompt prefixes of at least 1024 tokens, in 128-token steps.
PROMPT_CACHE_MIN_TOKENS = 1_024
PROMPT_CACHE_STEP_TOKENS = 128


@dataclass
class SampleAITrace:
    trace_id: str
    conversation_id: str
    spans: list[SpanEvent]


@dataclass
class _Usage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0

    def add(self, other: _Usage) -> None:
        self.input_tokens += other.input_tokens
        self.cached_input_tokens += other.cached_input_tokens
        self.output_tokens += other.output_tokens


def _attribute(value: str | bool | int | float) -> Attribute:
    if isinstance(value, bool):
        return {"type": "boolean", "value": value}
    if isinstance(value, int):
        return {"type": "integer", "value": value}
    if isinstance(value, float):
        return {"type": "double", "value": value}
    return {"type": "string", "value": value}


def _attributes(values: Mapping[str, str | bool | int | float | None]) -> Attributes:
    return {key: _attribute(value) for key, value in values.items() if value is not None}


def _string_value(attributes: Attributes, key: str) -> str | None:
    attribute = attributes.get(key)
    value = attribute["value"] if attribute is not None else None
    return value if isinstance(value, str) else None


def _int_value(attributes: Attributes, key: str) -> int:
    attribute = attributes.get(key)
    value = attribute["value"] if attribute is not None else None
    return value if isinstance(value, int) else 0


def _text_message(role: str, text: str) -> dict[str, object]:
    return {"role": role, "parts": [{"type": "text", "content": text}]}


def _tool_call_message(
    call_id: str, name: str, arguments: Mapping[str, object]
) -> dict[str, object]:
    return {
        "role": "assistant",
        "parts": [{"type": "tool_call", "id": call_id, "name": name, "arguments": arguments}],
        "finish_reason": "tool_call",
    }


def _tool_response_message(call_id: str, response: str) -> dict[str, object]:
    return {
        "role": "tool",
        "parts": [{"type": "tool_call_response", "id": call_id, "response": response}],
    }


def _model_costs(model: str) -> SampleModel:
    sample = SAMPLE_MODELS[model]
    metadata = ai_model_metadata_config()
    if metadata is None or (cached := metadata["models"].get(model)) is None:
        return sample

    costs = cached["costs"]
    return SampleModel(
        provider=sample.provider,
        origin=sample.origin,
        input_per_token=costs["inputPerToken"],
        output_per_token=costs["outputPerToken"],
        input_cached_per_token=costs["inputCachedPerToken"],
        context_size=cached.get("contextSize", sample.context_size),
    )


def _infer_operation_type(operation_name: str) -> str:
    if operation_name == "invoke_agent":
        return "agent"
    if operation_name == "execute_tool":
        return "tool"
    return "ai_client"


def _normalize_ai_attributes(
    attributes: Attributes, duration_s: float, model_costs: SampleModel
) -> None:
    """
    Adds the AI attributes that Relay derives in ``normalize_ai``
    (relay-event-normalization/src/eap/ai.rs), since this trace never passes through Relay.
    """
    operation_name = _string_value(attributes, ATTRIBUTE_NAMES.GEN_AI_OPERATION_NAME)
    if operation_name is None:
        return

    operation_type = _infer_operation_type(operation_name)
    attributes[ATTRIBUTE_NAMES.GEN_AI_OPERATION_TYPE] = _attribute(operation_type)

    if operation_type == "tool":
        if (
            result := _string_value(attributes, ATTRIBUTE_NAMES.GEN_AI_TOOL_CALL_RESULT)
        ) is not None:
            attributes[ATTRIBUTE_NAMES.GEN_AI_TOOL_CALL_RESULT_SIZE] = _attribute(
                len(result.encode())
            )
        return

    if (model := _string_value(attributes, ATTRIBUTE_NAMES.GEN_AI_REQUEST_MODEL)) is not None:
        attributes.setdefault(ATTRIBUTE_NAMES.GEN_AI_RESPONSE_MODEL, _attribute(model))

    input_tokens = _int_value(attributes, ATTRIBUTE_NAMES.GEN_AI_USAGE_INPUT_TOKENS)
    output_tokens = _int_value(attributes, ATTRIBUTE_NAMES.GEN_AI_USAGE_OUTPUT_TOKENS)
    cached_tokens = _int_value(attributes, ATTRIBUTE_NAMES.GEN_AI_USAGE_CACHE_READ_INPUT_TOKENS)
    if not input_tokens and not output_tokens:
        return

    total_tokens = input_tokens + output_tokens
    attributes[ATTRIBUTE_NAMES.GEN_AI_USAGE_TOTAL_TOKENS] = _attribute(total_tokens)
    if duration_s > 0 and output_tokens > 0:
        attributes[ATTRIBUTE_NAMES.GEN_AI_RESPONSE_TOKENS_PER_SECOND] = _attribute(
            output_tokens / duration_s
        )

    attributes[ATTRIBUTE_NAMES.GEN_AI_CONTEXT_WINDOW_SIZE] = _attribute(model_costs.context_size)
    attributes[ATTRIBUTE_NAMES.GEN_AI_CONTEXT_UTILIZATION] = _attribute(
        total_tokens / model_costs.context_size
    )

    # Cached tokens are a subset of the input tokens, billed at their own rate.
    cache_read_cost = cached_tokens * model_costs.input_cached_per_token
    input_cost = (input_tokens - cached_tokens) * model_costs.input_per_token + cache_read_cost
    output_cost = output_tokens * model_costs.output_per_token
    attributes.update(
        {
            ATTRIBUTE_NAMES.GEN_AI_COST_INPUT_TOKENS: _attribute(input_cost),
            ATTRIBUTE_NAMES.GEN_AI_COST_CACHE_READ_INPUT_TOKENS: _attribute(cache_read_cost),
            ATTRIBUTE_NAMES.GEN_AI_COST_CACHE_CREATION_INPUT_TOKENS: _attribute(0.0),
            ATTRIBUTE_NAMES.GEN_AI_COST_OUTPUT_TOKENS: _attribute(output_cost),
            ATTRIBUTE_NAMES.GEN_AI_COST_REASONING_OUTPUT_TOKENS: _attribute(0.0),
            ATTRIBUTE_NAMES.GEN_AI_COST_TOTAL_TOKENS: _attribute(input_cost + output_cost),
        }
    )


class _TraceBuilder:
    def __init__(
        self, project: Project, trace_id: str, start: float, model: str, rng: random.Random
    ) -> None:
        self.project = project
        self.trace_id = trace_id
        self.model = model
        self.model_costs = _model_costs(model)
        self.rng = rng
        self.now = start
        self.received = time.time()
        self.segment_id = uuid.uuid4().hex[:16]
        self.spans: list[SpanEvent] = []

    def advance(self, low_ms: float, high_ms: float) -> float:
        self.now += self.rng.uniform(low_ms, high_ms) / 1000
        return self.now

    def add_span(
        self,
        *,
        name: str,
        op: str,
        parent_span_id: str | None,
        start: float,
        end: float,
        attributes: Attributes,
        status: str = "ok",
        span_id: str | None = None,
    ) -> SpanEvent:
        is_segment = parent_span_id is None
        span_attributes: Attributes = {
            ATTRIBUTE_NAMES.SENTRY_OP: _attribute(op),
            ATTRIBUTE_NAMES.SENTRY_DESCRIPTION: _attribute(name),
            ATTRIBUTE_NAMES.SENTRY_SEGMENT_ID: _attribute(self.segment_id),
            **attributes,
        }
        if op.startswith("gen_ai."):
            span_attributes[ATTRIBUTE_NAMES.SENTRY_ORIGIN] = _attribute(self.model_costs.origin)
            _normalize_ai_attributes(span_attributes, end - start, self.model_costs)

        span: SpanEvent = {
            "organization_id": self.project.organization_id,
            "project_id": self.project.id,
            "trace_id": self.trace_id,
            "span_id": span_id or uuid.uuid4().hex[:16],
            "parent_span_id": parent_span_id,
            "start_timestamp": start,
            "end_timestamp": end,
            "retention_days": 90,
            "received": self.received,
            "name": name,
            "status": status,
            "is_segment": is_segment,
            "attributes": span_attributes,
        }
        self.spans.append(span)
        return span

    def chat(
        self,
        *,
        parent_span_id: str,
        conversation_id: str,
        messages: Sequence[Mapping[str, object]],
        output: Mapping[str, object],
        output_tokens: int,
        previous_input_tokens: int,
    ) -> _Usage:
        input_tokens = PROMPT_OVERHEAD_TOKENS + sum(
            len(json.dumps(message)) // 4 for message in messages
        )
        cached_tokens = 0
        if previous_input_tokens >= PROMPT_CACHE_MIN_TOKENS:
            cached_tokens = previous_input_tokens - previous_input_tokens % PROMPT_CACHE_STEP_TOKENS
        usage = _Usage(input_tokens, cached_tokens, output_tokens)

        start = self.advance(4, 12)
        # Time to first token plus decoding time per output token.
        end = self.advance(250 + output_tokens * 12, 500 + output_tokens * 20)
        self.add_span(
            name=f"chat {self.model}",
            op="gen_ai.chat",
            parent_span_id=parent_span_id,
            start=start,
            end=end,
            attributes=_attributes(
                {
                    ATTRIBUTE_NAMES.GEN_AI_OPERATION_NAME: "chat",
                    ATTRIBUTE_NAMES.GEN_AI_PROVIDER_NAME: self.model_costs.provider,
                    ATTRIBUTE_NAMES.GEN_AI_REQUEST_MODEL: self.model,
                    ATTRIBUTE_NAMES.GEN_AI_REQUEST_TEMPERATURE: 0.2,
                    ATTRIBUTE_NAMES.GEN_AI_REQUEST_MAX_TOKENS: 512,
                    ATTRIBUTE_NAMES.GEN_AI_RESPONSE_ID: f"resp_{uuid.uuid4().hex[:24]}",
                    ATTRIBUTE_NAMES.GEN_AI_RESPONSE_STREAMING: False,
                    ATTRIBUTE_NAMES.GEN_AI_CONVERSATION_ID: conversation_id,
                    ATTRIBUTE_NAMES.GEN_AI_SYSTEM_INSTRUCTIONS: json.dumps(
                        [{"type": "text", "content": SYSTEM_PROMPT}]
                    ),
                    ATTRIBUTE_NAMES.GEN_AI_TOOL_DEFINITIONS: json.dumps(TOOL_DEFINITIONS),
                    ATTRIBUTE_NAMES.GEN_AI_INPUT_MESSAGES: json.dumps(list(messages)),
                    ATTRIBUTE_NAMES.GEN_AI_OUTPUT_MESSAGES: json.dumps([output]),
                    ATTRIBUTE_NAMES.GEN_AI_USAGE_INPUT_TOKENS: usage.input_tokens,
                    ATTRIBUTE_NAMES.GEN_AI_USAGE_CACHE_READ_INPUT_TOKENS: usage.cached_input_tokens,
                    ATTRIBUTE_NAMES.GEN_AI_USAGE_OUTPUT_TOKENS: usage.output_tokens,
                }
            ),
        )
        return usage

    def tool(
        self,
        *,
        parent_span_id: str,
        conversation_id: str,
        name: str,
        description: str,
        arguments: Mapping[str, object],
        result: str,
        url: str,
        http_status: int,
    ) -> None:
        ok = http_status < 400
        tool_span_id = uuid.uuid4().hex[:16]
        start = self.advance(3, 8)
        http_start = self.advance(1, 4)
        http_end = self.advance(60, 340)
        end = self.advance(1, 5)

        self.add_span(
            name=f"execute_tool {name}",
            op="gen_ai.execute_tool",
            span_id=tool_span_id,
            parent_span_id=parent_span_id,
            start=start,
            end=end,
            status="ok" if ok else "internal_error",
            attributes=_attributes(
                {
                    ATTRIBUTE_NAMES.GEN_AI_OPERATION_NAME: "execute_tool",
                    ATTRIBUTE_NAMES.GEN_AI_TOOL_NAME: name,
                    ATTRIBUTE_NAMES.GEN_AI_TOOL_DESCRIPTION: description,
                    "gen_ai.tool.type": "function",
                    ATTRIBUTE_NAMES.GEN_AI_TOOL_CALL_ARGUMENTS: json.dumps(arguments),
                    ATTRIBUTE_NAMES.GEN_AI_TOOL_CALL_RESULT: result,
                    ATTRIBUTE_NAMES.GEN_AI_CONVERSATION_ID: conversation_id,
                }
            ),
        )

        host = url.split("/")[2]
        self.add_span(
            name=f"GET {url}",
            op="http.client",
            parent_span_id=tool_span_id,
            start=http_start,
            end=http_end,
            status="ok" if ok else "unavailable",
            attributes=_attributes(
                {
                    ATTRIBUTE_NAMES.SENTRY_CATEGORY: "http",
                    ATTRIBUTE_NAMES.SENTRY_NORMALIZED_DESCRIPTION: f"GET https://{host}",
                    ATTRIBUTE_NAMES.SENTRY_ORIGIN: "auto.http.httpx",
                    ATTRIBUTE_NAMES.HTTP_REQUEST_METHOD: "GET",
                    ATTRIBUTE_NAMES.HTTP_RESPONSE_STATUS_CODE: http_status,
                    ATTRIBUTE_NAMES.SERVER_ADDRESS: host,
                    ATTRIBUTE_NAMES.URL_FULL: url,
                }
            ),
        )


def build_sample_ai_trace(
    project: Project,
    *,
    end: datetime,
    city: str = DEFAULT_CITY,
    model: str = DEFAULT_MODEL,
    tool_error: bool = False,
    seed: int | None = None,
) -> SampleAITrace:
    """
    Builds the spans of one agent run as Relay would write them to ``ingest-spans``.

    With ``tool_error``, the first weather lookup fails with an HTTP 503 and the model
    retries it, so the trace has a failed tool call.
    """
    if model not in SAMPLE_MODELS:
        raise ValueError(f"Unknown sample model {model!r}, expected one of {list(SAMPLE_MODELS)}")

    rng = random.Random(seed)
    city_rng = random.Random(city)
    latitude, longitude, country, timezone_name = CITY_COORDINATES.get(
        city,
        (
            round(city_rng.uniform(-60, 70), 4),
            round(city_rng.uniform(-180, 180), 4),
            "Unknown",
            "UTC",
        ),
    )
    temperature = round(city_rng.uniform(-5, 32), 1)
    condition = city_rng.choice(WEATHER_CONDITIONS)
    wind_speed = round(city_rng.uniform(2, 35), 1)
    humidity = city_rng.randint(30, 95)

    trace_id = uuid.uuid4().hex
    conversation_id = f"conv_{uuid.uuid4().hex}"
    # Build on a relative timeline, then shift every span so the trace ends at `end`.
    builder = _TraceBuilder(project, trace_id, start=0.0, model=model, rng=rng)
    segment_span_id = builder.segment_id
    agent_span_id = uuid.uuid4().hex[:16]
    agent_start = builder.advance(8, 25)

    question = f"What's the weather in {city}?"
    messages: list[dict[str, object]] = [_text_message("user", question)]
    usage = _Usage()
    previous_input_tokens = 0

    def call_model(output: dict[str, object], output_tokens: int) -> None:
        nonlocal previous_input_tokens
        call_usage = builder.chat(
            parent_span_id=agent_span_id,
            conversation_id=conversation_id,
            messages=messages,
            output=output,
            output_tokens=output_tokens,
            previous_input_tokens=previous_input_tokens,
        )
        usage.add(call_usage)
        previous_input_tokens = call_usage.input_tokens
        messages.append(output)

    def call_tool(
        name: str,
        arguments: dict[str, object],
        result: dict[str, object],
        url: str,
        http_status: int,
    ) -> None:
        call_id = f"call_{uuid.uuid4().hex[:24]}"
        call_model(_tool_call_message(call_id, name, arguments), rng.randint(16, 32))
        result_json = json.dumps(result)
        builder.tool(
            parent_span_id=agent_span_id,
            conversation_id=conversation_id,
            name=name,
            description=TOOL_DESCRIPTIONS[name],
            arguments=arguments,
            result=result_json,
            url=url,
            http_status=http_status,
        )
        messages.append(_tool_response_message(call_id, result_json))

    call_tool(
        "get_coordinates",
        {"city": city},
        {
            "name": city,
            "latitude": latitude,
            "longitude": longitude,
            "country": country,
            "timezone": timezone_name,
        },
        f"https://geocoding-api.open-meteo.com/v1/search?name={city.replace(' ', '+')}&count=1",
        200,
    )

    weather_arguments = {"latitude": latitude, "longitude": longitude, "unit": "celsius"}
    weather_url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={latitude}&longitude={longitude}"
        "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
    )
    if tool_error:
        call_tool(
            "get_current_weather",
            weather_arguments,
            {"error": "Weather service unavailable (HTTP 503), try again."},
            weather_url,
            503,
        )
    call_tool(
        "get_current_weather",
        weather_arguments,
        {
            "temperature": temperature,
            "unit": "celsius",
            "condition": condition,
            "wind_speed_kmh": wind_speed,
            "relative_humidity": humidity,
        },
        weather_url,
        200,
    )

    answer = (
        f"It's currently {temperature}°C in {city} with {condition.lower()}, "
        f"{humidity}% humidity and winds around {wind_speed} km/h."
    )
    call_model(
        {**_text_message("assistant", answer), "finish_reason": "stop"},
        rng.randint(38, 72),
    )

    agent_end = builder.advance(2, 8)
    builder.add_span(
        name=f"invoke_agent {AGENT_NAME}",
        op="gen_ai.invoke_agent",
        span_id=agent_span_id,
        parent_span_id=segment_span_id,
        start=agent_start,
        end=agent_end,
        attributes=_attributes(
            {
                ATTRIBUTE_NAMES.GEN_AI_OPERATION_NAME: "invoke_agent",
                ATTRIBUTE_NAMES.GEN_AI_AGENT_NAME: AGENT_NAME,
                ATTRIBUTE_NAMES.GEN_AI_PROVIDER_NAME: builder.model_costs.provider,
                ATTRIBUTE_NAMES.GEN_AI_REQUEST_MODEL: model,
                ATTRIBUTE_NAMES.GEN_AI_CONVERSATION_ID: conversation_id,
                ATTRIBUTE_NAMES.GEN_AI_SYSTEM_INSTRUCTIONS: json.dumps(
                    [{"type": "text", "content": SYSTEM_PROMPT}]
                ),
                ATTRIBUTE_NAMES.GEN_AI_TOOL_DEFINITIONS: json.dumps(TOOL_DEFINITIONS),
                ATTRIBUTE_NAMES.GEN_AI_INPUT_MESSAGES: json.dumps([messages[0]]),
                ATTRIBUTE_NAMES.GEN_AI_OUTPUT_MESSAGES: json.dumps([messages[-1]]),
                # Agent spans carry the usage of all model calls they made.
                ATTRIBUTE_NAMES.GEN_AI_USAGE_INPUT_TOKENS: usage.input_tokens,
                ATTRIBUTE_NAMES.GEN_AI_USAGE_CACHE_READ_INPUT_TOKENS: usage.cached_input_tokens,
                ATTRIBUTE_NAMES.GEN_AI_USAGE_OUTPUT_TOKENS: usage.output_tokens,
            }
        ),
    )

    segment_end = builder.advance(3, 15)
    builder.add_span(
        name="POST /api/chat",
        op="http.server",
        span_id=segment_span_id,
        parent_span_id=None,
        start=0.0,
        end=segment_end,
        attributes=_attributes(
            {
                ATTRIBUTE_NAMES.SENTRY_CATEGORY: "http",
                ATTRIBUTE_NAMES.SENTRY_ORIGIN: "auto.http.starlette",
                ATTRIBUTE_NAMES.SENTRY_PLATFORM: "python",
                ATTRIBUTE_NAMES.SENTRY_SDK_NAME: "sentry.python.fastapi",
                ATTRIBUTE_NAMES.SENTRY_SDK_VERSION: "2.40.0",
                ATTRIBUTE_NAMES.SENTRY_ENVIRONMENT: SAMPLE_ENVIRONMENT,
                ATTRIBUTE_NAMES.SENTRY_RELEASE: SAMPLE_RELEASE,
                ATTRIBUTE_NAMES.HTTP_REQUEST_METHOD: "POST",
                ATTRIBUTE_NAMES.HTTP_RESPONSE_STATUS_CODE: 200,
                ATTRIBUTE_NAMES.URL_PATH: "/api/chat",
                ATTRIBUTE_NAMES.USER_EMAIL: "user@example.com",
                ATTRIBUTE_NAMES.USER_ID: "42",
            }
        ),
    )

    offset = end.timestamp() - segment_end
    for span in builder.spans:
        span["start_timestamp"] += offset
        span["end_timestamp"] += offset
    return SampleAITrace(trace_id=trace_id, conversation_id=conversation_id, spans=builder.spans)


def process_sample_ai_trace(spans: list[SpanEvent]) -> list[TraceItem]:
    """Runs the spans through the segment pipeline and converts them to EAP trace items."""
    return [convert_span_to_item(span) for span in process_segment(spans)]


def store_sample_ai_trace(spans: list[SpanEvent]) -> int:
    """
    Produces the processed spans to ``snuba-items`` and returns how many it produced.

    Snuba's ``eap_items`` consumer writes them to ClickHouse a few seconds later.
    """
    items = process_sample_ai_trace(spans)
    producer = get_arroyo_producer("sentry.ai_monitoring.sample_trace", Topic.SNUBA_ITEMS)
    topic = ArroyoTopic(get_topic_definition(Topic.SNUBA_ITEMS)["real_topic_name"])
    try:
        futures = [
            producer.produce(
                topic,
                KafkaPayload(
                    None,
                    item.SerializeToString(),
                    [
                        ("item_type", str(item.item_type).encode("ascii")),
                        ("project_id", str(item.project_id).encode("ascii")),
                    ],
                ),
            )
            for item in items
        ]
        for future in futures:
            future.result(timeout=10)
    finally:
        producer.close().result(timeout=10)
    return len(items)
