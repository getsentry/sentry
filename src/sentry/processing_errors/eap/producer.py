from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any

from arroyo import Topic as ArroyoTopic
from arroyo.backends.kafka import KafkaPayload, KafkaProducer
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_kafka_schemas.codecs import Codec
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem
from taskbroker_client.state import current_task

from sentry import quotas
from sentry.conf.types.kafka_definition import Topic, get_topic_codec
from sentry.options.rollout import in_random_rollout
from sentry.search.eap.rpc_utils import anyvalue
from sentry.utils import metrics
from sentry.utils.arroyo_producer import (
    SingletonProducer,
    get_arroyo_producer,
    get_future_tracking_producer,
)
from sentry.utils.eap import hex_to_item_id
from sentry.utils.kafka_config import get_topic_definition
from sentry.utils.safe import get_path

if TYPE_CHECKING:
    from sentry.models.project import Project

logger = logging.getLogger(__name__)

PROCESSING_ERROR_NAMESPACE = uuid.UUID("a4d8f4e2-1b3c-4a9d-9e1f-5c2b1a0d7f6e")
EAP_ITEMS_CODEC: Codec[TraceItem] = get_topic_codec(Topic.SNUBA_ITEMS)


def _get_eap_items_producer(name: str = "sentry.processing_errors.eap.producer") -> KafkaProducer:
    return get_arroyo_producer(
        name=name,
        topic=Topic.SNUBA_ITEMS,
    )


_eap_producer = SingletonProducer(_get_eap_items_producer)
_eap_tp_name = "sentry.processing_errors.eap.taskproducer"
_eap_task_producer = get_future_tracking_producer(
    producer_name=_eap_tp_name, producer_factory=partial(_get_eap_items_producer, name=_eap_tp_name)
)


def produce_processing_errors_to_eap(
    project: Project,
    event_data: Mapping[str, Any],
    processing_errors: Sequence[Mapping[str, Any]],
    group_id: int | None = None,
    title: str | None = None,
) -> None:
    """
    Produces processing errors as TraceItems to the EAP topic.

    Each processing error becomes one TraceItem with the error metadata
    stored as attributes. This enables querying processing errors in EAP
    for configuration issue detection.
    """
    trace_id = get_path(event_data, "contexts", "trace", "trace_id")
    if trace_id is None:
        logger.debug("Skipping EAP processing error production: missing trace_id")
        return

    try:
        topic = get_topic_definition(Topic.SNUBA_ITEMS)["real_topic_name"]
        timestamp = Timestamp(seconds=int(event_data["timestamp"]))
        retention_days = quotas.backend.get_event_retention(organization=project.organization) or 90

        release = event_data.get("release")
        environment = event_data.get("environment")
        platform = event_data.get("platform")
        sdk = event_data.get("sdk") or {}
        sdk_name = sdk.get("name")
        sdk_version = sdk.get("version")
        received = (
            Timestamp(seconds=int(event_data["received"]))
            if "received" in event_data
            else timestamp
        )

        count = 0
        for index, error in enumerate(processing_errors):
            attributes: dict[str, Any] = {
                "event_id": event_data["event_id"],
                "error_type": error.get("type", "unknown"),
            }

            if "symbolicator_type" in error:
                attributes["symbolicator_type"] = error["symbolicator_type"]

            # A symbolication error names the file that Sentry could not find or
            # use. The key depends on which symbolication produced the error:
            #   native: `image_path` and `image_uuid` of the debug image
            #   JavaScript: `url`, `sourcemap` or `source`
            #   JVM: `mapping_uuid` of the ProGuard mapping
            # Other processing errors, such as schema errors from Relay, have none
            # of these keys and get neither attribute.
            #
            # `js_missing_sources_content` has `sourcemap` and `source`: the source
            # map does not contain the content of that source file. `sourcemap`
            # goes first, because the user fixes the error with a new source map.
            file_name = (
                error.get("image_path")
                or error.get("url")
                or error.get("sourcemap")
                or error.get("source")
            )
            if file_name is not None:
                attributes["file_name"] = file_name

            debug_id = error.get("image_uuid") or error.get("mapping_uuid")
            if debug_id is not None:
                attributes["debug_id"] = debug_id

            if release is not None:
                attributes["release"] = release

            if environment is not None:
                attributes["environment"] = environment

            if platform is not None:
                attributes["platform"] = platform

            if sdk_name is not None:
                attributes["sdk_name"] = sdk_name

            if sdk_version is not None:
                attributes["sdk_version"] = sdk_version

            if title is not None:
                attributes["title"] = title

            if group_id is not None:
                attributes["group_id"] = group_id

            item_id = hex_to_item_id(
                uuid.uuid5(PROCESSING_ERROR_NAMESPACE, f"{event_data['event_id']}:{index}").hex
            )

            trace_item = TraceItem(
                organization_id=project.organization_id,
                project_id=project.id,
                item_id=item_id,
                item_type=TraceItemType.TRACE_ITEM_TYPE_PROCESSING_ERROR,
                timestamp=timestamp,
                received=received,
                trace_id=trace_id,
                retention_days=retention_days,
                attributes={k: anyvalue(v) for k, v in attributes.items()},
                client_sample_rate=1.0,
                server_sample_rate=1.0,
            )

            payload = KafkaPayload(None, EAP_ITEMS_CODEC.encode(trace_item), [])
            if current_task() is not None and in_random_rollout(
                "tasks.producer.processing-errors.rollout"
            ):
                _eap_task_producer.produce(ArroyoTopic(topic), payload)
            else:
                _eap_producer.produce(ArroyoTopic(topic), payload)
            count += 1

        metrics.incr(
            "processing_errors.eap.produced",
            amount=count,
            sample_rate=1.0,
        )

    except Exception:
        logger.exception("Failed to produce processing errors to EAP")
        metrics.incr(
            "processing_errors.eap.produce_failed",
            sample_rate=1.0,
        )
