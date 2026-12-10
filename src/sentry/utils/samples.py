import logging
import os.path
import random
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, cast
from uuid import uuid4

import sentry_sdk
from django.core.exceptions import SuspiciousFileOperation
from sentry_conventions.attributes import ATTRIBUTE_NAMES
from sentry_kafka_schemas.schema_types.ingest_spans_v1 import SpanEvent
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem

from sentry.constants import DATA_ROOT, INTEGRATION_ID_TO_PLATFORM_DATA, STATIC_ROOT
from sentry.event_manager import EventManager, set_tag
from sentry.interfaces.user import User as UserInterface
from sentry.models.project import Project
from sentry.services.eventstore.models import Event
from sentry.spans.consumers.process_segments.types import Attribute, Attributes
from sentry.spans.grouping.utils import hash_values
from sentry.utils import json
from sentry.utils.dates import deprecated_utcnow
from sentry.utils.platform_categories import CONSOLES

logger = logging.getLogger(__name__)
epoch = datetime.fromtimestamp(0)


def random_normal(mu: float, sigma: float, minimum: float, maximum: float | None = None) -> float:
    random_value = max(random.normalvariate(mu, sigma), minimum)
    if maximum is not None:
        random_value = min(random_value, maximum)
    return random_value


def random_ip() -> str:
    not_valid = [10, 127, 169, 172, 192]

    first = random.randrange(1, 256)
    while first in not_valid:
        first = random.randrange(1, 256)

    return ".".join(
        (
            str(first),
            str(random.randrange(1, 256)),
            str(random.randrange(1, 256)),
            str(random.randrange(1, 256)),
        )
    )


def random_geo() -> dict[str, str]:
    return random.choice(
        [
            {"country_code": "US", "region": "CA", "city": "San Francisco"},
            {"country_code": "AU", "region": "VIC", "city": "Melbourne"},
            {"country_code": "GB", "region": "H9", "city": "London"},
        ]
    )


def random_username() -> str:
    return random.choice(
        [
            "jess",
            "david",
            "chris",
            "eric",
            "katie",
            "ben",
            "armin",
            "saloni",
            "max",
            "meredith",
            "matt",
            "sentry",
        ]
    )


def name_for_username(username: str) -> str:
    return {
        "ben": "Ben Vinegar",
        "chris": "Chris Jennings",
        "david": "David Cramer",
        "matt": "Matt Robenolt",
        "jess": "Jess MacQueen",
        "katie": "Katie Lundsgaard",
        "saloni": "Saloni Dudziak",
        "max": "Max Bittker",
        "meredith": "Meredith Heller",
        "eric": "Eric Feng",
        "armin": "Armin Ronacher",
    }.get(username, username.replace("_", " ").title())


def generate_user(
    username: str | None = None,
    email: str | None = None,
    ip_address: str | None = None,
    id: int | None = None,
) -> dict[str, Any]:
    if username is None and email is None:
        username = random_username()
        email = f"{username}@example.com"
    user = UserInterface.to_python(
        {
            "id": id,
            "username": username,
            "email": email,
            "ip_address": ip_address or random_ip(),
            "name": name_for_username(cast(str, username)),
            "geo": random_geo(),
        }
    )
    assert user is not None
    return user.to_json()


def load_data(
    platform: str | None,
    default: str | None = None,
    sample_name: str | None = None,
    timestamp: datetime | None = None,
    start_timestamp: datetime | None = None,
    trace: str | None = None,
    span_id: str | None = None,
    spans: Sequence[dict[str, object]] | None = None,
    trace_context: dict[str, object] | None = None,
    fingerprint: list[str] | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    # NOTE: Before editing this data, make sure you understand the context
    # in which its being used. It is NOT only used for local development and
    # has production consequences.
    #   * bin/load-mocks to generate fake data for local testing
    #   * When a new project is created, a fake event is generated as a "starter"
    #     event so it's not an empty project.
    #   * When a user clicks Test Configuration from notification plugin settings page,
    #     a fake event is generated to go through the pipeline.
    data = None
    language = None
    platform_data = INTEGRATION_ID_TO_PLATFORM_DATA.get(platform or "")

    if platform_data is not None and platform_data["type"] != "language":
        language = platform_data["language"]

    samples_root = os.path.join(DATA_ROOT, "samples")

    # this loop will try to load the specified platform first, but if we do not
    # have a specific sample for it, we then move on to the `language`, then the `default`.
    # The `default` is set to `javascript` in ./src/sentry/api/endpoints/project_create_sample.py
    # on the `ProjectCreateSampleEndpoint`
    for sample in (platform, language, default):
        if not sample:
            continue

        # Verify the requested path is valid and disallow path traversal attempts
        json_file = f"{sample}.json"

        expected_commonpath = os.path.realpath(
            samples_root
        )  # .realpath() ensures symlinks are handled
        json_path = os.path.join(samples_root, json_file)
        json_real_path = os.path.realpath(json_path)

        if expected_commonpath != os.path.commonpath([expected_commonpath, json_real_path]):
            raise SuspiciousFileOperation("potential path traversal attack detected")

        # the requested `sample` does not exist, so continue through to the next iteration
        if not os.path.exists(json_path):
            continue

        if not os.path.isfile(json_path):
            raise IsADirectoryError("expected file but found a directory instead")

        if not sample_name and platform is not None:
            try:
                sample_name = INTEGRATION_ID_TO_PLATFORM_DATA[platform]["name"]
            except KeyError:
                pass

        # XXX: At this point, it's assumed that `json_path` was safely found
        # within `samples_root` due to the checks above and cannot traverse
        # into paths.
        with open(json_path) as fp:
            data = json.load(fp)
            break

    if data is None:
        return cast("dict[str, Any]", None)

    if platform in ("csp", "hkpk", "expectct", "expectstaple"):
        return data

    # Generate a timestamp in the present.
    if timestamp is None:
        timestamp = deprecated_utcnow() - timedelta(minutes=1)
        timestamp = timestamp - timedelta(microseconds=timestamp.microsecond % 1000)
    timestamp = timestamp.replace(tzinfo=timezone.utc)
    data.setdefault("timestamp", timestamp.timestamp())
    if start_timestamp:
        start_timestamp = start_timestamp.replace(tzinfo=timezone.utc)
        data.setdefault("start_timestamp", start_timestamp.timestamp())

    if data.get("type") == "transaction":
        if start_timestamp is None:
            start_timestamp = timestamp - timedelta(seconds=3)
        else:
            start_timestamp = start_timestamp.replace(tzinfo=timezone.utc)
        data["start_timestamp"] = start_timestamp.timestamp()

        if trace is None:
            trace = uuid4().hex
        if span_id is None:
            span_id = uuid4().hex[:16]

        for tag in data["tags"]:
            if tag[0] == "trace":
                tag[1] = trace
            elif tag[0] == "trace.span":
                tag[1] = span_id
        data["contexts"]["trace"]["trace_id"] = trace
        data["contexts"]["trace"]["span_id"] = span_id
        if trace_context is not None:
            data["contexts"]["trace"].update(trace_context)
        if spans is not None:
            data["spans"] = spans

        for span in data.get("spans", []):
            # Use data to generate span timestamps consistently and based
            # on event timestamp
            duration = span.get("data", {}).get("duration", 10.0)
            offset = span.get("data", {}).get("offset", 0)

            # Span doesn't have a parent, make it the transaction
            if span.get("parent_span_id") is None:
                span["parent_span_id"] = span_id
            if span.get("span_id") is None:
                span["span_id"] = uuid4().hex[:16]

            span_start = data["start_timestamp"] + offset
            span["trace_id"] = trace
            span.setdefault("start_timestamp", span_start)
            span.setdefault("timestamp", span_start + duration)

        measurements = data.get("measurements")

        if measurements:
            measurement_markers = {}
            for key, entry in measurements.items():
                if key in [
                    "fp",
                    "fcp",
                    "lcp",
                    "fid",
                    "time_to_initial_display",
                    "time_to_full_display",
                ]:
                    measurement_markers[f"mark.{key}"] = {
                        "unit": "none",
                        "value": round(data["start_timestamp"] + entry["value"] / 1000, 3),
                    }
            measurements.update(measurement_markers)

    if fingerprint is not None:
        if data.get("type") == "transaction":
            for f in fingerprint:
                f_data = f.split("-", 1)
                if len(f_data) < 2:
                    raise ValueError(
                        "Invalid performance fingerprint data. Format must be 'group_type-fingerprint'."
                    )
        else:
            if not isinstance(fingerprint, list):
                raise ValueError("Invalid fingerprint. Fingerprint must be a list of strings.")

        data["fingerprint"] = fingerprint

    if event_id is not None:
        data["event_id"] = event_id

    data["platform"] = platform
    data.setdefault(
        "logentry", {"formatted": f"This is an example {sample_name or platform} exception"}
    )
    data.setdefault(
        "user",
        generate_user(ip_address="127.0.0.1", username="sentry", id=1, email="sentry@example.com"),
    )
    data.setdefault(
        "extra",
        {
            "session": {"foo": "bar"},
            "results": [1, 2, 3, 4, 5],
            "emptyList": [],
            "emptyMap": {},
            "length": 10837790,
            "unauthorized": False,
            "url": "http://example.org/foo/bar/",
        },
    )
    data.setdefault("modules", {"my.package": "1.0.0"})
    data.setdefault(
        "request",
        {
            "cookies": "foo=bar;biz=baz",
            "url": "http://example.com/foo",
            "headers": {
                "Referer": "http://example.com",
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 6.2; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/28.0.1500.72 Safari/537.36",
            },
            "env": {"ENV": "prod"},
            "query_string": "foo=bar",
            "data": '{"hello": "world"}',
            "method": "GET",
        },
    )

    return data


def load_console_screenshot() -> str | None:
    expected_commonpath = os.path.realpath(os.path.join(STATIC_ROOT, "images"))
    image_path = os.path.join(expected_commonpath, "console-screenshot.png")
    image_real_path = os.path.realpath(image_path)

    if expected_commonpath != os.path.commonpath([expected_commonpath, image_real_path]):
        raise SuspiciousFileOperation("illegal path access")

    if os.path.exists(image_path):
        return image_path
    else:
        return None


def create_console_screenshot_attachment(event: Event, project: Project, platform: str) -> None:
    from sentry.attachments.base import CachedAttachment
    from sentry.models.eventattachment import EventAttachment

    screenshot_path = load_console_screenshot()

    if not screenshot_path:
        return None

    try:
        with open(screenshot_path, "rb") as f:
            image_data = f.read()
    except OSError:
        return None

    try:
        attachment = CachedAttachment(
            name="screenshot.png",
            content_type="image/png",
            data=image_data,
            type="event.attachment",
        )

        file_result = EventAttachment.putfile(project.id, attachment)

        assert attachment.name is not None
        EventAttachment.objects.create(
            event_id=event.event_id,
            project_id=project.id,
            group_id=event.group_id,
            type=attachment.type,
            name=attachment.name,
            content_type=file_result.content_type,
            size=file_result.size,
            sha1=file_result.sha1,
            blob_path=file_result.blob_path,
        )
    except Exception as e:
        sentry_sdk.capture_exception(e)
        return None


def create_n_plus_one_issue(data: dict[str, Any]) -> None:
    timestamp = datetime.fromtimestamp(data["start_timestamp"])
    n_plus_one_db_duration = timedelta(milliseconds=100)
    n_plus_one_db_current_offset = timestamp
    parent_span_id = data["spans"][0]["parent_span_id"]
    trace_id = data["contexts"]["trace"]["trace_id"]
    data["spans"].append(
        {
            "timestamp": (timestamp + n_plus_one_db_duration).timestamp(),
            "start_timestamp": (timestamp + timedelta(milliseconds=10)).timestamp(),
            "description": "SELECT `books_book`.`id`, `books_book`.`title`, `books_book`.`author_id` FROM `books_book` ORDER BY `books_book`.`id` DESC LIMIT 10",
            "op": "db",
            "parent_span_id": parent_span_id,
            "span_id": uuid4().hex[:16],
            "hash": "858fea692d4d93e8",
            "trace_id": trace_id,
        }
    )
    for i in range(200):
        n_plus_one_db_duration += timedelta(milliseconds=200) + timedelta(milliseconds=1)
        n_plus_one_db_current_offset = timestamp + n_plus_one_db_duration
        data["spans"].append(
            {
                "timestamp": (
                    n_plus_one_db_current_offset + timedelta(milliseconds=200)
                ).timestamp(),
                "start_timestamp": (
                    n_plus_one_db_current_offset + timedelta(milliseconds=1)
                ).timestamp(),
                "description": "SELECT `books_author`.`id`, `books_author`.`name` FROM `books_author` WHERE `books_author`.`id` = %s LIMIT 21",
                "op": "db",
                "span_id": uuid4().hex[:16],
                "parent_span_id": parent_span_id,
                "hash": "63f1e89e6a073441",
                "trace_id": trace_id,
            }
        )
    data["spans"].append(
        {
            "timestamp": (
                timestamp + n_plus_one_db_duration + timedelta(milliseconds=200)
            ).timestamp(),
            "start_timestamp": timestamp.timestamp(),
            "description": "new",
            "op": "django.view",
            "parent_span_id": uuid4().hex[:16],
            "span_id": parent_span_id,
            "hash": "0f43fb6f6e01ca52",
            "trace_id": trace_id,
        }
    )


def create_db_main_thread_issue(data: dict[str, Any]) -> None:
    timestamp = datetime.fromtimestamp(data["start_timestamp"])
    span_duration = timedelta(milliseconds=100)
    parent_span_id = data["spans"][0]["parent_span_id"]
    trace_id = data["contexts"]["trace"]["trace_id"]
    data["spans"].append(
        {
            "timestamp": (timestamp + span_duration).timestamp(),
            "start_timestamp": (timestamp + timedelta(milliseconds=10)).timestamp(),
            "description": "SELECT `books_book`.`id`, `books_book`.`title`, `books_book`.`author_id` FROM `books_book` ORDER BY `books_book`.`id` DESC LIMIT 10",
            "op": "db",
            "parent_span_id": parent_span_id,
            "span_id": uuid4().hex[:16],
            "hash": "858fea692d4d93e8",
            "trace_id": trace_id,
            "data": {"blocked_main_thread": True},
        }
    )


PERFORMANCE_ISSUE_CREATORS = {
    "n+1": create_n_plus_one_issue,
    "db-main-thread": create_db_main_thread_issue,
}


def create_sample_event(
    project: Project,
    platform: str | None = None,
    default: str | None = None,
    raw: bool = True,
    sample_name: str | None = None,
    timestamp: datetime | None = None,
    start_timestamp: datetime | None = None,
    trace: str | None = None,
    span_id: str | None = None,
    spans: Sequence[dict[str, object]] | None = None,
    tagged: bool = False,
    performance_issues: Sequence[str] | None = None,
    **kwargs: Any,
) -> Event | None:
    if not platform and not default:
        return None

    data = load_data(
        platform,
        default,
        sample_name,
        timestamp,
        start_timestamp,
        trace,
        span_id,
        spans,
    )
    assert data is not None

    for key in ["parent_span_id", "hash", "exclusive_time"]:
        if key in kwargs:
            data["contexts"]["trace"][key] = kwargs.pop(key)
    if performance_issues:
        for issue in performance_issues:
            if issue in PERFORMANCE_ISSUE_CREATORS:
                PERFORMANCE_ISSUE_CREATORS[issue](data)

    data.update(kwargs)
    event = create_sample_event_basic(data, project.id, raw=raw, tagged=tagged)

    if platform in CONSOLES:
        create_console_screenshot_attachment(event, project, platform)

    return event


def create_sample_event_basic(
    data: dict[str, Any],
    project_id: int,
    raw: bool = True,
    skip_send_first_transaction: bool = False,
    tagged: bool = False,
) -> Event:
    if tagged:
        set_tag(data, "sample_event", "yes")
    manager = EventManager(data)
    manager.normalize()
    return manager.save(
        project_id, raw=raw, skip_send_first_transaction=skip_send_first_transaction
    )


def create_trace(
    slow: bool,
    start_timestamp: datetime,
    timestamp: datetime,
    user: object,
    trace_id: str,
    parent_span_id: str | None,
    data: dict[str, Any],
) -> None:
    """A recursive function that creates the events of a trace"""
    frontend = data.get("frontend")
    mobile = data.get("mobile")

    current_span_id = uuid4().hex[:16]
    spans = []
    new_start = start_timestamp + timedelta(milliseconds=random_normal(50, 25, 10))
    new_end = timestamp - timedelta(milliseconds=random_normal(50, 25, 10))

    for child in data["children"]:
        span_id = uuid4().hex[:16]
        description = f"GET {child['transaction']}"
        duration = random_normal((new_end - new_start).total_seconds(), 0.25, 0.01)
        spans.append(
            {
                "same_process_as_parent": True,
                "op": "http",
                "description": description,
                "data": {
                    "duration": duration,
                    "offset": 0.02,
                },
                "span_id": span_id,
                "trace_id": trace_id,
                "hash": hash_values([description]),
                # not the best but just set the exclusive time
                # equal to the duration to get some span data
                "exclusive_time": duration,
            }
        )
        create_trace(
            slow,
            start_timestamp + timedelta(milliseconds=random_normal(50, 25, 10)),
            timestamp - timedelta(milliseconds=random_normal(50, 25, 10)),
            user,
            trace_id,
            span_id,
            child,
        )

    if frontend:
        platform = "javascript"
    elif mobile:
        platform = "android"
    else:
        platform = "python"

    for _ in range(data.get("errors", 0)):
        create_sample_event(
            project=data["project"],
            platform=platform,
            user=user,
            transaction=data["transaction"],
            contexts={
                "trace": {
                    "type": "trace",
                    "trace_id": trace_id,
                    "span_id": random.choice(spans + [{"span_id": current_span_id}])["span_id"],
                }
            },
        )

    if frontend:
        txn_platform = "javascript-transaction"
        measurements = {
            "fp": {"value": random_normal(1250 - 50, 200, 500)},
            "fcp": {"value": random_normal(1250 - 50, 200, 500)},
            "lcp": {"value": random_normal(2800 - 50, 400, 2000)},
            "fid": {"value": random_normal(5 - 0.125, 2, 1)},
        }
    elif mobile:
        txn_platform = "android-transaction"
        measurements = {
            "time_to_initial_display": {"value": random_normal(2200 - 50, 400, 2000)},
            "time_to_full_display": {"value": random_normal(3500 - 50, 400, 2000)},
        }
    else:
        txn_platform = "transaction"
        measurements = {}
    create_sample_event(
        project=data["project"],
        platform=txn_platform,
        transaction=data["transaction"],
        event_id=uuid4().hex,
        user=user,
        timestamp=timestamp,
        start_timestamp=start_timestamp,
        measurements=measurements,
        # Root
        parent_span_id=parent_span_id,
        span_id=current_span_id,
        trace=trace_id,
        spans=spans,
        hash=hash_values([data["transaction"]]),
        performance_issues=data.get("performance_issues"),
        # not the best but just set the exclusive time
        # equal to the duration to get some span data
        exclusive_time=(timestamp - start_timestamp).total_seconds(),
    )
    # try to give clickhouse some breathing room
    if slow:
        time.sleep(0.05)


# AI agent trace for local development: a small tool-calling agent answering
# "What's the weather in <city>?":
#
#     POST /api/chat                                   http.server (segment)
#     └── invoke_agent Weather Agent                   gen_ai.invoke_agent
#         ├── chat gpt-4o-mini                         gen_ai.chat -> calls get_coordinates
#         ├── execute_tool get_coordinates             gen_ai.execute_tool
#         │   └── GET https://geocoding-api.open-meteo.com/v1/search
#         ├── chat gpt-4o-mini                         gen_ai.chat -> calls get_current_weather
#         ├── execute_tool get_current_weather         gen_ai.execute_tool
#         │   └── GET https://api.open-meteo.com/v1/forecast
#         └── chat gpt-4o-mini                         gen_ai.chat -> final answer
#
# Spans are built in the shape that Relay writes to the ``ingest-spans`` topic, then run
# through the real segment pipeline (``process_segment``) and produced to ``snuba-items``,
# the same path the ``process-segments`` consumer takes. Relay is skipped, so the spans set
# the attributes that the AI product reads, such as ``gen_ai.operation.type`` and
# ``gen_ai.cost.total_tokens``, directly, as SDKs may.

AI_TRACE_AGENT_NAME = "Weather Agent"
_AI_MODEL = "gpt-4o-mini"
_AI_PROVIDER = "openai"
_AI_ORIGIN = "auto.ai.openai_agents"
_AI_DEFAULT_CITY = "Vienna"
_AI_RELEASE = "weather-agent@1.4.2"
_AI_ENVIRONMENT = "production"


AI_TRACE_CITIES: Mapping[str, tuple[float, float, str, str]] = {
    "Vienna": (48.2085, 16.3721, "Austria", "Europe/Vienna"),
    "Amsterdam": (52.374, 4.8897, "Netherlands", "Europe/Amsterdam"),
    "Berlin": (52.5244, 13.4105, "Germany", "Europe/Berlin"),
    "San Francisco": (37.7749, -122.4194, "United States", "America/Los_Angeles"),
    "Toronto": (43.7064, -79.3986, "Canada", "America/Toronto"),
    "Tokyo": (35.6895, 139.6917, "Japan", "Asia/Tokyo"),
}

_AI_WEATHER_CONDITIONS = ("Clear sky", "Partly cloudy", "Overcast", "Light rain", "Fog", "Snow")

_AI_SYSTEM_PROMPT = (
    "You are a friendly weather assistant. Always look up the coordinates of a city "
    "before fetching its weather. Answer in one or two short sentences and use the "
    "units the user asked for, defaulting to Celsius."
)

_AI_TOOL_DESCRIPTIONS: Mapping[str, str] = {
    "get_coordinates": "Look up the latitude and longitude of a city.",
    "get_current_weather": "Get the current weather at a location.",
}

_AI_TOOL_DEFINITIONS: list[dict[str, object]] = [
    {
        "type": "function",
        "name": "get_coordinates",
        "description": _AI_TOOL_DESCRIPTIONS["get_coordinates"],
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
    },
    {
        "type": "function",
        "name": "get_current_weather",
        "description": _AI_TOOL_DESCRIPTIONS["get_current_weather"],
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
class _AIUsage:
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    cost: float

    def attributes(self) -> Attributes:
        return _span_attributes(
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
_AI_COORDINATES_CALL = _AIUsage(
    input_tokens=1200, cached_input_tokens=0, output_tokens=19, cost=0.0001914
)
_AI_WEATHER_CALL = _AIUsage(
    input_tokens=1298, cached_input_tokens=1152, output_tokens=24, cost=0.0001227
)
_AI_WEATHER_RETRY_CALL = _AIUsage(
    input_tokens=1394, cached_input_tokens=1280, output_tokens=25, cost=0.0001281
)
_AI_ANSWER_CALL = _AIUsage(
    input_tokens=1452, cached_input_tokens=1280, output_tokens=58, cost=0.0001566
)


def _span_attribute(value: str | bool | int | float) -> Attribute:
    if isinstance(value, bool):
        return {"type": "boolean", "value": value}
    if isinstance(value, int):
        return {"type": "integer", "value": value}
    if isinstance(value, float):
        return {"type": "double", "value": value}
    return {"type": "string", "value": value}


def _span_attributes(values: Mapping[str, str | bool | int | float | None]) -> Attributes:
    return {key: _span_attribute(value) for key, value in values.items() if value is not None}


def _ai_text_message(role: str, text: str) -> dict[str, object]:
    return {"role": role, "parts": [{"type": "text", "content": text}]}


def _ai_tool_call_message(
    call_id: str, name: str, arguments: Mapping[str, object]
) -> dict[str, object]:
    return {
        "role": "assistant",
        "parts": [{"type": "tool_call", "id": call_id, "name": name, "arguments": arguments}],
        "finish_reason": "tool_call",
    }


def _ai_tool_response_message(call_id: str, response: str) -> dict[str, object]:
    return {
        "role": "tool",
        "parts": [{"type": "tool_call_response", "id": call_id, "response": response}],
    }


class _AITraceBuilder:
    def __init__(self, project: Project, trace_id: str, start: float, rng: random.Random) -> None:
        self.project = project
        self.trace_id = trace_id
        self.rng = rng
        self.now = start
        self.received = time.time()
        self.segment_id = uuid4().hex[:16]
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
            ATTRIBUTE_NAMES.SENTRY_OP: _span_attribute(op),
            ATTRIBUTE_NAMES.SENTRY_DESCRIPTION: _span_attribute(name),
            ATTRIBUTE_NAMES.SENTRY_SEGMENT_ID: _span_attribute(self.segment_id),
            **attributes,
        }
        if op.startswith("gen_ai."):
            span_attributes[ATTRIBUTE_NAMES.SENTRY_ORIGIN] = _span_attribute(_AI_ORIGIN)

        span: SpanEvent = {
            "organization_id": self.project.organization_id,
            "project_id": self.project.id,
            "trace_id": self.trace_id,
            "span_id": span_id or uuid4().hex[:16],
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
        usage: _AIUsage,
    ) -> None:
        start = self.advance(4, 12)
        # Time to first token plus decoding time per output token.
        end = self.advance(250 + usage.output_tokens * 12, 500 + usage.output_tokens * 20)
        self.add_span(
            name=f"chat {_AI_MODEL}",
            op="gen_ai.chat",
            parent_span_id=parent_span_id,
            start=start,
            end=end,
            attributes=_span_attributes(
                {
                    ATTRIBUTE_NAMES.GEN_AI_OPERATION_NAME: "chat",
                    ATTRIBUTE_NAMES.GEN_AI_OPERATION_TYPE: "ai_client",
                    ATTRIBUTE_NAMES.GEN_AI_PROVIDER_NAME: _AI_PROVIDER,
                    ATTRIBUTE_NAMES.GEN_AI_REQUEST_MODEL: _AI_MODEL,
                    ATTRIBUTE_NAMES.GEN_AI_RESPONSE_MODEL: _AI_MODEL,
                    ATTRIBUTE_NAMES.GEN_AI_REQUEST_TEMPERATURE: 0.2,
                    ATTRIBUTE_NAMES.GEN_AI_REQUEST_MAX_TOKENS: 512,
                    ATTRIBUTE_NAMES.GEN_AI_RESPONSE_ID: f"resp_{uuid4().hex[:24]}",
                    ATTRIBUTE_NAMES.GEN_AI_RESPONSE_STREAMING: False,
                    ATTRIBUTE_NAMES.GEN_AI_CONVERSATION_ID: conversation_id,
                    ATTRIBUTE_NAMES.GEN_AI_SYSTEM_INSTRUCTIONS: json.dumps(
                        [{"type": "text", "content": _AI_SYSTEM_PROMPT}]
                    ),
                    ATTRIBUTE_NAMES.GEN_AI_TOOL_DEFINITIONS: json.dumps(_AI_TOOL_DEFINITIONS),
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
        tool_span_id = uuid4().hex[:16]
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
            attributes=_span_attributes(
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
            attributes=_span_attributes(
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
    city: str = _AI_DEFAULT_CITY,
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
    latitude, longitude, country, timezone_name = AI_TRACE_CITIES.get(
        city,
        (
            round(city_rng.uniform(-60, 70), 4),
            round(city_rng.uniform(-180, 180), 4),
            "Unknown",
            "UTC",
        ),
    )
    temperature = round(city_rng.uniform(-5, 32), 1)
    condition = city_rng.choice(_AI_WEATHER_CONDITIONS)
    wind_speed = round(city_rng.uniform(2, 35), 1)
    humidity = city_rng.randint(30, 95)

    trace_id = uuid4().hex
    conversation_id = f"conv_{uuid4().hex}"
    # Build on a relative timeline, then shift every span so the trace ends at `end`.
    builder = _AITraceBuilder(project, trace_id, start=0.0, rng=rng)
    segment_span_id = builder.segment_id
    agent_span_id = uuid4().hex[:16]
    agent_start = builder.advance(8, 25)

    question = f"What's the weather in {city}?"
    messages: list[dict[str, object]] = [_ai_text_message("user", question)]
    calls: list[_AIUsage] = []

    def call_model(output: dict[str, object], usage: _AIUsage) -> None:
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
        usage: _AIUsage,
        name: str,
        arguments: dict[str, object],
        result: dict[str, object],
        url: str,
        http_status: int,
    ) -> None:
        call_id = f"call_{uuid4().hex[:24]}"
        call_model(_ai_tool_call_message(call_id, name, arguments), usage)
        result_json = json.dumps(result)
        builder.tool(
            parent_span_id=agent_span_id,
            conversation_id=conversation_id,
            name=name,
            description=_AI_TOOL_DESCRIPTIONS[name],
            arguments=arguments,
            result=result_json,
            url=url,
            http_status=http_status,
        )
        messages.append(_ai_tool_response_message(call_id, result_json))

    call_tool(
        _AI_COORDINATES_CALL,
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
            _AI_WEATHER_CALL,
            "get_current_weather",
            weather_arguments,
            {"error": "Weather service unavailable (HTTP 503), try again."},
            weather_url,
            503,
        )
    call_tool(
        _AI_WEATHER_RETRY_CALL if tool_error else _AI_WEATHER_CALL,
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
        {**_ai_text_message("assistant", answer), "finish_reason": "stop"},
        _AI_ANSWER_CALL,
    )
    # Agent spans carry the usage of all model calls they made.
    agent_usage = _AIUsage(
        input_tokens=sum(call.input_tokens for call in calls),
        cached_input_tokens=sum(call.cached_input_tokens for call in calls),
        output_tokens=sum(call.output_tokens for call in calls),
        cost=sum(call.cost for call in calls),
    )

    agent_end = builder.advance(2, 8)
    builder.add_span(
        name=f"invoke_agent {AI_TRACE_AGENT_NAME}",
        op="gen_ai.invoke_agent",
        span_id=agent_span_id,
        parent_span_id=segment_span_id,
        start=agent_start,
        end=agent_end,
        attributes=_span_attributes(
            {
                ATTRIBUTE_NAMES.GEN_AI_OPERATION_NAME: "invoke_agent",
                ATTRIBUTE_NAMES.GEN_AI_OPERATION_TYPE: "agent",
                ATTRIBUTE_NAMES.GEN_AI_AGENT_NAME: AI_TRACE_AGENT_NAME,
                ATTRIBUTE_NAMES.GEN_AI_PROVIDER_NAME: _AI_PROVIDER,
                ATTRIBUTE_NAMES.GEN_AI_REQUEST_MODEL: _AI_MODEL,
                ATTRIBUTE_NAMES.GEN_AI_RESPONSE_MODEL: _AI_MODEL,
                ATTRIBUTE_NAMES.GEN_AI_CONVERSATION_ID: conversation_id,
                ATTRIBUTE_NAMES.GEN_AI_SYSTEM_INSTRUCTIONS: json.dumps(
                    [{"type": "text", "content": _AI_SYSTEM_PROMPT}]
                ),
                ATTRIBUTE_NAMES.GEN_AI_TOOL_DEFINITIONS: json.dumps(_AI_TOOL_DEFINITIONS),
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
        attributes=_span_attributes(
            {
                ATTRIBUTE_NAMES.SENTRY_CATEGORY: "http",
                ATTRIBUTE_NAMES.SENTRY_ORIGIN: "auto.http.starlette",
                ATTRIBUTE_NAMES.SENTRY_PLATFORM: "python",
                ATTRIBUTE_NAMES.SENTRY_SDK_NAME: "sentry.python.fastapi",
                ATTRIBUTE_NAMES.SENTRY_SDK_VERSION: "2.40.0",
                ATTRIBUTE_NAMES.SENTRY_ENVIRONMENT: _AI_ENVIRONMENT,
                ATTRIBUTE_NAMES.SENTRY_RELEASE: _AI_RELEASE,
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
    from sentry.spans.consumers.process_segments.convert import convert_span_to_item
    from sentry.spans.consumers.process_segments.message import process_segment

    return [convert_span_to_item(span) for span in process_segment(spans)]


def store_sample_ai_trace(spans: list[SpanEvent]) -> int:
    """
    Produces the processed spans to ``snuba-items`` and returns how many it produced.

    Snuba's ``eap_items`` consumer writes them to ClickHouse a few seconds later.
    """
    from arroyo import Topic as ArroyoTopic
    from arroyo.backends.kafka import KafkaPayload

    from sentry.conf.types.kafka_definition import Topic
    from sentry.utils.arroyo_producer import get_arroyo_producer
    from sentry.utils.kafka_config import get_topic_definition

    items = process_sample_ai_trace(spans)
    producer = get_arroyo_producer("sentry.utils.samples.ai_trace", Topic.SNUBA_ITEMS)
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
