"""
Builds and stores a realistic AI agent trace for local development.

The trace models a small tool-calling agent answering "What's the weather in <city>?":

    POST /api/chat                                   http.server (segment)
    └── invoke_agent Weather Agent                   gen_ai.invoke_agent
        ├── chat gpt-4o-mini                         gen_ai.chat -> calls get_coordinates
        ├── execute_tool get_coordinates             gen_ai.execute_tool
        │   └── GET https://geocoding-api.open-meteo.com/v1/search
        ├── chat gpt-4o-mini                         gen_ai.chat -> calls get_current_weather
        ├── execute_tool get_current_weather         gen_ai.execute_tool
        │   └── GET https://api.open-meteo.com/v1/forecast
        └── chat gpt-4o-mini                         gen_ai.chat -> final answer

Spans are built in the shape that Relay writes to the ``ingest-spans`` topic, then run
through the real segment pipeline (``process_segment``) and produced to ``snuba-items``,
the same path the ``process-segments`` consumer takes. Relay is skipped, so the spans set
the attributes that the AI product reads, such as ``gen_ai.operation.type`` and
``gen_ai.cost.total_tokens``, directly, as SDKs may.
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
from sentry.spans.consumers.process_segments.convert import convert_span_to_item
from sentry.spans.consumers.process_segments.message import process_segment
from sentry.spans.consumers.process_segments.types import Attribute, Attributes
from sentry.utils import json
from sentry.utils.arroyo_producer import get_arroyo_producer
from sentry.utils.kafka_config import get_topic_definition

AGENT_NAME = "Weather Agent"
MODEL = "gpt-4o-mini"
PROVIDER = "openai"
ORIGIN = "auto.ai.openai_agents"
DEFAULT_CITY = "Vienna"
SAMPLE_RELEASE = "weather-agent@1.4.2"
SAMPLE_ENVIRONMENT = "production"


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


@dataclass
class SampleAITrace:
    trace_id: str
    conversation_id: str
    spans: list[SpanEvent]


@dataclass(frozen=True)
class _Usage:
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    cost: float

    def attributes(self) -> Attributes:
        return _attributes(
            {
                ATTRIBUTE_NAMES.GEN_AI_USAGE_INPUT_TOKENS: self.input_tokens,
                ATTRIBUTE_NAMES.GEN_AI_USAGE_CACHE_READ_INPUT_TOKENS: self.cached_input_tokens,
                ATTRIBUTE_NAMES.GEN_AI_USAGE_OUTPUT_TOKENS: self.output_tokens,
                ATTRIBUTE_NAMES.GEN_AI_USAGE_TOTAL_TOKENS: self.input_tokens + self.output_tokens,
                ATTRIBUTE_NAMES.GEN_AI_COST_TOTAL_TOKENS: self.cost,
            }
        )


# Usage and cost in USD of each model call, at gpt-4o-mini list prices per million tokens:
# $0.15 for input, $0.075 for cached input, and $0.60 for output. Every call resends the
# system prompt and the tool definitions, so later calls mostly hit the prompt cache.
COORDINATES_CALL = _Usage(
    input_tokens=1200, cached_input_tokens=0, output_tokens=19, cost=0.0001914
)
WEATHER_CALL = _Usage(input_tokens=1298, cached_input_tokens=1152, output_tokens=24, cost=0.0001227)
WEATHER_RETRY_CALL = _Usage(
    input_tokens=1394, cached_input_tokens=1280, output_tokens=25, cost=0.0001281
)
ANSWER_CALL = _Usage(input_tokens=1452, cached_input_tokens=1280, output_tokens=58, cost=0.0001566)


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


class _TraceBuilder:
    def __init__(self, project: Project, trace_id: str, start: float, rng: random.Random) -> None:
        self.project = project
        self.trace_id = trace_id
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
            span_attributes[ATTRIBUTE_NAMES.SENTRY_ORIGIN] = _attribute(ORIGIN)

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
        usage: _Usage,
    ) -> None:
        start = self.advance(4, 12)
        # Time to first token plus decoding time per output token.
        end = self.advance(250 + usage.output_tokens * 12, 500 + usage.output_tokens * 20)
        self.add_span(
            name=f"chat {MODEL}",
            op="gen_ai.chat",
            parent_span_id=parent_span_id,
            start=start,
            end=end,
            attributes=_attributes(
                {
                    ATTRIBUTE_NAMES.GEN_AI_OPERATION_NAME: "chat",
                    ATTRIBUTE_NAMES.GEN_AI_OPERATION_TYPE: "ai_client",
                    ATTRIBUTE_NAMES.GEN_AI_PROVIDER_NAME: PROVIDER,
                    ATTRIBUTE_NAMES.GEN_AI_REQUEST_MODEL: MODEL,
                    ATTRIBUTE_NAMES.GEN_AI_RESPONSE_MODEL: MODEL,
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
                }
            )
            | usage.attributes(),
        )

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
                    ATTRIBUTE_NAMES.GEN_AI_OPERATION_TYPE: "tool",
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
    tool_error: bool = False,
    seed: int | None = None,
) -> SampleAITrace:
    """
    Builds the spans of one agent run as Relay would write them to ``ingest-spans``.

    With ``tool_error``, the first weather lookup fails with an HTTP 503 and the model
    retries it, so the trace has a failed tool call.
    """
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
    builder = _TraceBuilder(project, trace_id, start=0.0, rng=rng)
    segment_span_id = builder.segment_id
    agent_span_id = uuid.uuid4().hex[:16]
    agent_start = builder.advance(8, 25)

    question = f"What's the weather in {city}?"
    messages: list[dict[str, object]] = [_text_message("user", question)]
    calls: list[_Usage] = []

    def call_model(output: dict[str, object], usage: _Usage) -> None:
        builder.chat(
            parent_span_id=agent_span_id,
            conversation_id=conversation_id,
            messages=messages,
            output=output,
            usage=usage,
        )
        calls.append(usage)
        messages.append(output)

    def call_tool(
        usage: _Usage,
        name: str,
        arguments: dict[str, object],
        result: dict[str, object],
        url: str,
        http_status: int,
    ) -> None:
        call_id = f"call_{uuid.uuid4().hex[:24]}"
        call_model(_tool_call_message(call_id, name, arguments), usage)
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
        COORDINATES_CALL,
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
            WEATHER_CALL,
            "get_current_weather",
            weather_arguments,
            {"error": "Weather service unavailable (HTTP 503), try again."},
            weather_url,
            503,
        )
    call_tool(
        WEATHER_RETRY_CALL if tool_error else WEATHER_CALL,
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
        ANSWER_CALL,
    )
    # Agent spans carry the usage of all model calls they made.
    agent_usage = _Usage(
        input_tokens=sum(call.input_tokens for call in calls),
        cached_input_tokens=sum(call.cached_input_tokens for call in calls),
        output_tokens=sum(call.output_tokens for call in calls),
        cost=sum(call.cost for call in calls),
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
                ATTRIBUTE_NAMES.GEN_AI_OPERATION_TYPE: "agent",
                ATTRIBUTE_NAMES.GEN_AI_AGENT_NAME: AGENT_NAME,
                ATTRIBUTE_NAMES.GEN_AI_PROVIDER_NAME: PROVIDER,
                ATTRIBUTE_NAMES.GEN_AI_REQUEST_MODEL: MODEL,
                ATTRIBUTE_NAMES.GEN_AI_RESPONSE_MODEL: MODEL,
                ATTRIBUTE_NAMES.GEN_AI_CONVERSATION_ID: conversation_id,
                ATTRIBUTE_NAMES.GEN_AI_SYSTEM_INSTRUCTIONS: json.dumps(
                    [{"type": "text", "content": SYSTEM_PROMPT}]
                ),
                ATTRIBUTE_NAMES.GEN_AI_TOOL_DEFINITIONS: json.dumps(TOOL_DEFINITIONS),
                ATTRIBUTE_NAMES.GEN_AI_INPUT_MESSAGES: json.dumps([messages[0]]),
                ATTRIBUTE_NAMES.GEN_AI_OUTPUT_MESSAGES: json.dumps([messages[-1]]),
            }
        )
        | agent_usage.attributes(),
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
