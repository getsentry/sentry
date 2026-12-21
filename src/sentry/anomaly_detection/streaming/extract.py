"""Stateless translation of error events and spans into observations.

See the AD2 Streaming Extraction spec for the field mapping. These functions
hold no state and do no I/O, so the consumers only decode, call them and produce.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import meteorjson as orjson
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_pb2 import AnyValue, TraceItem

from sentry.anomaly_detection.streaming.observation import Kind, Observation

SPAN_ITEM_TYPE_HEADER = str(TraceItemType.TRACE_ITEM_TYPE_SPAN).encode("ascii")
OK_STATUSES = frozenset({"ok", "cancelled", "unknown"})


def is_span(headers: Sequence[tuple[str, bytes]]) -> bool:
    """Check the `item_type` header so other trace items are skipped before decoding."""
    return any(key == "item_type" and value == SPAN_ITEM_TYPE_HEADER for key, value in headers)


def user_hash(user: str) -> int:
    return int.from_bytes(hashlib.blake2b(user.encode(), digest_size=8).digest(), "big")


def _tags(event: Mapping[str, Any]) -> dict[str, str]:
    tags: dict[str, str] = {}
    for tag in event.get("tags") or ():
        if isinstance(tag, (list, tuple)) and len(tag) == 2 and tag[1] is not None:
            tags[str(tag[0])] = str(tag[1])
    return tags


def extract_error(raw: bytes) -> Observation | None:
    """Translate an `events` topic message; returns None for anything but an insert."""
    message = orjson.loads(raw)
    if not isinstance(message, list) or len(message) < 4 or message[1] != "insert":
        return None
    _, _, event, state = message[:4]
    data = event.get("data") or {}
    tags = _tags(data)
    received = data.get("received")
    user = tags.get("sentry:user")
    return Observation(
        project_id=int(event["project_id"]),
        env=tags.get("environment", ""),
        timestamp_ms=int(datetime.fromisoformat(event["datetime"]).timestamp() * 1000),
        received_ms=int(float(received) * 1000) if received is not None else 0,
        id=event["event_id"],
        kind=Kind.ERROR,
        dim="",
        weight=1.0,
        release=tags.get("sentry:release") or None,
        user_hash=user_hash(user) if user else None,
        group_id=event.get("group_id"),
        title=data.get("title"),
        is_new=state.get("is_new"),
        is_regression=state.get("is_regression"),
    )


def _string(attributes: Mapping[str, AnyValue], key: str) -> str | None:
    value = attributes.get(key)
    if value is None or not value.HasField("string_value"):
        return None
    return value.string_value


def _number(attributes: Mapping[str, AnyValue], key: str) -> float | None:
    value = attributes.get(key)
    if value is None:
        return None
    match value.WhichOneof("value"):
        case "int_value":
            return float(value.int_value)
        case "double_value":
            return value.double_value
        case "string_value":
            try:
                return float(value.string_value)
            except ValueError:
                return None
    return None


def _kinds(attributes: Mapping[str, AnyValue]) -> list[tuple[Kind, str]]:
    """The kinds a span counts as, each with its slice dimension."""
    kinds: list[tuple[Kind, str]] = []
    is_segment = attributes.get("sentry.is_segment")
    if is_segment is not None and is_segment.bool_value:
        kinds.append((Kind.SEGMENT, _string(attributes, "sentry.segment_name") or ""))
    if _string(attributes, "sentry.category") == "db":
        kinds.append((Kind.DB_SPAN, _string(attributes, "db.name") or ""))
    if _string(attributes, "sentry.op") == "http.client":
        kinds.append((Kind.HTTP_CLIENT_SPAN, _string(attributes, "sentry.domain") or ""))
    return kinds


def extract_span(raw: bytes) -> list[Observation]:
    """Translate a span from `snuba-items`: one observation per kind it matches."""
    item = TraceItem()
    item.ParseFromString(raw)
    attributes = item.attributes
    kinds = _kinds(attributes)
    if not kinds:
        return []

    status = _string(attributes, "sentry.status")
    # An unset sample rate reads as 0; treat it as 1.
    weight = 1.0 / ((item.client_sample_rate or 1.0) * (item.server_sample_rate or 1.0))
    http_status = _number(attributes, "http.response.status_code")
    return [
        Observation(
            project_id=item.project_id,
            env=_string(attributes, "sentry.environment") or "",
            timestamp_ms=item.timestamp.ToMilliseconds(),
            received_ms=item.received.ToMilliseconds(),
            id=item.item_id.hex(),
            kind=kind,
            dim=dim,
            weight=weight,
            duration_ms=_number(attributes, "sentry.duration_ms"),
            http_status=(
                int(http_status) if kind is Kind.SEGMENT and http_status is not None else None
            ),
            failed_status=bool(status) and status not in OK_STATUSES,
        )
        for kind, dim in kinds
    ]
