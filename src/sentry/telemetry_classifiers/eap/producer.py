from __future__ import annotations

import math
import uuid
from collections.abc import Mapping
from datetime import datetime

from arroyo import Topic as ArroyoTopic
from arroyo.backends.kafka import KafkaPayload, KafkaProducer
from django.utils import timezone
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_kafka_schemas.codecs import Codec
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_pb2 import CategoryCount, Outcomes, TraceItem

from sentry import options
from sentry.conf.types.kafka_definition import Topic, get_topic_codec
from sentry.models.project import Project
from sentry.search.eap.rpc_utils import anyvalue
from sentry.utils.arroyo_producer import get_arroyo_producer, get_future_tracking_producer
from sentry.utils.eap import hex_to_item_id
from sentry.utils.kafka_config import get_topic_definition

type EnrichmentAttributeValue = (
    str | bool | int | float | list[str] | list[bool] | list[int] | list[float]
)

# UUIDv5 combines this namespace with each idempotency key to create deterministic item IDs.
# It is not a Kafka namespace or secret. Changing it changes every item ID and breaks retry
# idempotency; it provides collision isolation, not security.
ENRICHMENT_NAMESPACE = uuid.UUID("98bf1b4e-0a58-426f-81f5-fe27689fde74")
_EAP_WRITE_ENABLED = "telemetry-classifiers.eap-write.enabled"
_SNUBA_ITEMS_CODEC: Codec[TraceItem] = get_topic_codec(Topic.SNUBA_ITEMS)
_snuba_items_topic = ArroyoTopic(get_topic_definition(Topic.SNUBA_ITEMS)["real_topic_name"])


def _get_snuba_items_producer() -> KafkaProducer:
    return get_arroyo_producer(
        name="sentry.telemetry_classifiers.eap.snuba_items",
        topic=Topic.SNUBA_ITEMS,
    )


_snuba_items_producer = get_future_tracking_producer(
    producer_name="sentry.telemetry_classifiers.eap.snuba_items",
    producer_factory=_get_snuba_items_producer,
)


def _sample_rate(name: str, value: float) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or not 0 < value <= 1:
        raise ValueError(f"{name} must be greater than 0 and at most 1")
    return float(value)


def _timestamp(value: datetime) -> Timestamp:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    timestamp = Timestamp()
    timestamp.FromDatetime(value)
    return timestamp


def _session_id(value: str | None) -> str:
    """The dashed form of a session id. EAP's session_id column is a UUID, so others are
    dropped."""
    if not value:
        return ""
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return ""


def produce_enrichment_attributes(
    project: Project,
    *,
    idempotency_key: str,
    trace_id: str,
    timestamp: datetime,
    retention_days: int,
    attributes: Mapping[str, EnrichmentAttributeValue],
    conversation_id: str | None = None,
    session_id: str | None = None,
    client_sample_rate: float = 1.0,
    server_sample_rate: float = 1.0,
    item_type: TraceItemType.ValueType = TraceItemType.TRACE_ITEM_TYPE_ENRICHMENT_ATTRIBUTES,
    billed_category: int | None = None,
) -> None:
    """Publish classifier attributes to EAP.

    Callers must derive the idempotency key and timestamp from stable source data so task retries
    replace the same EAP item. Results are enrichment items; a verdict about a session is also
    written as a session item (`item_type`), see `sentry.telemetry_classifiers.sessions`.

    With ``billed_category``, the item counts as one item of that data category, and Snuba emits
    its ``ACCEPTED`` outcome once it is stored, as for the items Relay writes.
    """
    if not options.get(_EAP_WRITE_ENABLED):
        return

    if not idempotency_key:
        raise ValueError("idempotency_key must not be empty")

    normalized_trace_id = uuid.UUID(trace_id).hex
    key = f"{project.organization_id}:{project.id}:{idempotency_key}"
    if item_type != TraceItemType.TRACE_ITEM_TYPE_ENRICHMENT_ATTRIBUTES:
        # Another item of the same result must not share its id.
        key = f"{key}:{item_type}"
    item_id = uuid.uuid5(ENRICHMENT_NAMESPACE, key)

    trace_item = TraceItem(
        organization_id=project.organization_id,
        project_id=project.id,
        item_id=hex_to_item_id(item_id.hex),
        item_type=item_type,
        timestamp=_timestamp(timestamp),
        received=_timestamp(timezone.now()),
        trace_id=normalized_trace_id,
        conversation_id=conversation_id or "",
        session_id=_session_id(session_id),
        retention_days=retention_days,
        downsampled_retention_days=retention_days,
        attributes={key: anyvalue(value) for key, value in attributes.items()},
        client_sample_rate=_sample_rate("client_sample_rate", client_sample_rate),
        server_sample_rate=_sample_rate("server_sample_rate", server_sample_rate),
    )
    if billed_category is not None:
        trace_item.outcomes.CopyFrom(
            Outcomes(
                key_id=0,
                category_count=[CategoryCount(data_category=int(billed_category), quantity=1)],
            )
        )
    # Adding headers let consumers route items without decoding the full protobuf message
    # E.g. they can decide to skip processing item if it doesn't match specific item_type
    payload = KafkaPayload(
        None,
        _SNUBA_ITEMS_CODEC.encode(trace_item),
        [
            ("item_type", str(trace_item.item_type).encode("ascii")),
            ("project_id", str(project.id).encode("ascii")),
        ],
    )
    _snuba_items_producer.produce(_snuba_items_topic, payload)
