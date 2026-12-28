"""Session item rows as Relay writes them, for tests and local development.

`build_session_update_item` makes one EAP row of one session update. `build_session_items` makes
the rows of a whole session: init, an optional error bump, and the end.

Run `python -m sentry.sessions_v2.fixtures --help` with the venv's python to produce a few
sessions into the local Kafka topic, as Relay does, or straight into Snuba.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem


def _anyvalue(value: Any) -> Any:
    from sentry.search.eap.rpc_utils import anyvalue

    return anyvalue(value)


def _timestamp(value: datetime) -> Timestamp:
    timestamp = Timestamp()
    timestamp.FromDatetime(value)
    return timestamp


def _item_id(session_id: str, sequence: int) -> bytes:
    # Deterministic, so producing the same fixture twice replaces the rows.
    return uuid.uuid5(uuid.UUID(session_id), str(sequence)).bytes


def build_session_update_item(
    *,
    organization_id: int,
    project_id: int,
    session_id: str,
    timestamp: datetime,
    started: datetime,
    status: str = "ok",
    sequence: int = 0,
    init: bool = False,
    errors: int = 0,
    release: str | None = None,
    environment: str | None = None,
    user: Mapping[str, str] | None = None,
    lifecycle: str | None = None,
    end_reason: str | None = None,
    attributes: Mapping[str, Any] | None = None,
    conversation_id: str = "",
    retention_days: int = 90,
) -> TraceItem:
    """One row of a session: its state after one update."""
    session_id = str(uuid.UUID(session_id))
    attrs: dict[str, Any] = {
        "session.status": status,
        "session.errors": errors,
        "session.sequence": sequence,
        "session.init": init,
        "session.started": started.timestamp(),
        "session.duration": max((timestamp - started).total_seconds(), 0.0),
        "sentry.sdk.name": "sentry.python",
        "sentry.sdk.version": "3.0.0",
    }
    if release is not None:
        attrs["release"] = release
    if environment is not None:
        attrs["environment"] = environment
    if lifecycle is not None:
        attrs["session.lifecycle"] = lifecycle
    if end_reason is not None:
        attrs["session.end_reason"] = end_reason
    for key, value in (user or {}).items():
        attrs[f"user.{key}"] = value
    attrs.update(attributes or {})

    return TraceItem(
        organization_id=organization_id,
        project_id=project_id,
        item_type=TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
        item_id=_item_id(session_id, sequence),
        trace_id=uuid.UUID(session_id).hex,
        session_id=session_id,
        conversation_id=conversation_id,
        timestamp=_timestamp(timestamp),
        received=_timestamp(timestamp),
        retention_days=retention_days,
        downsampled_retention_days=retention_days,
        attributes={key: _anyvalue(value) for key, value in attrs.items() if value is not None},
        client_sample_rate=1.0,
        server_sample_rate=1.0,
    )


@dataclass
class FixtureSession:
    """A whole session, to turn into its rows."""

    organization_id: int
    project_id: int
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started: datetime = field(default_factory=lambda: datetime.now(UTC) - timedelta(minutes=10))
    duration: timedelta = timedelta(minutes=5)
    status: str = "exited"
    errors: int = 0
    release: str | None = "demo@1.0.0"
    environment: str | None = "production"
    user: Mapping[str, str] | None = None
    lifecycle: str | None = "session"
    attributes: Mapping[str, Any] = field(default_factory=dict)
    conversation_id: str = ""


def build_session_items(session: FixtureSession) -> list[TraceItem]:
    """The rows Relay writes for a session: init, an error bump when it has errors, the end."""
    common: dict[str, Any] = dict(
        organization_id=session.organization_id,
        project_id=session.project_id,
        session_id=session.session_id,
        started=session.started,
        release=session.release,
        environment=session.environment,
        user=session.user,
        lifecycle=session.lifecycle,
        attributes=session.attributes,
        conversation_id=session.conversation_id,
    )
    items = [build_session_update_item(timestamp=session.started, init=True, sequence=0, **common)]
    sequence = 1
    if session.errors:
        items.append(
            build_session_update_item(
                timestamp=session.started + session.duration / 2,
                sequence=sequence,
                errors=session.errors,
                status="ok",
                **common,
            )
        )
        sequence += 1
    if session.status != "ok":
        end_reason = {"crashed": "crash", "abnormal": "process_exit"}.get(session.status, "idle")
        items.append(
            build_session_update_item(
                timestamp=session.started + session.duration,
                sequence=sequence,
                errors=session.errors,
                status=session.status,
                end_reason=end_reason,
                **common,
            )
        )
    return items


def produce_to_kafka(items: Sequence[TraceItem]) -> None:
    """Produce rows into the `snuba-items` topic, the way Relay does."""
    from arroyo import Topic as ArroyoTopic
    from arroyo.backends.kafka import KafkaPayload

    from sentry.conf.types.kafka_definition import Topic, get_topic_codec
    from sentry.utils.arroyo_producer import get_arroyo_producer
    from sentry.utils.kafka_config import get_topic_definition

    codec = get_topic_codec(Topic.SNUBA_ITEMS)
    topic = ArroyoTopic(get_topic_definition(Topic.SNUBA_ITEMS)["real_topic_name"])
    producer = get_arroyo_producer(name="sentry.sessions_v2.fixtures", topic=Topic.SNUBA_ITEMS)
    futures = [
        producer.produce(
            topic,
            KafkaPayload(
                None,
                codec.encode(item),
                [
                    ("item_type", str(item.item_type).encode("ascii")),
                    ("project_id", str(item.project_id).encode("ascii")),
                ],
            ),
        )
        for item in items
    ]
    for future in futures:
        future.result(timeout=30)
    producer.close()


def insert_into_snuba(items: Sequence[TraceItem]) -> None:
    """Insert rows straight into ClickHouse through Snuba's test endpoint, skipping Kafka."""
    import requests
    from django.conf import settings

    from sentry.utils.eap import EAP_ITEMS_INSERT_ENDPOINT

    files = {f"eap_items_{i}": item.SerializeToString() for i, item in enumerate(items)}
    response = requests.post(
        settings.SENTRY_SNUBA + EAP_ITEMS_INSERT_ENDPOINT, files=files, timeout=30
    )
    response.raise_for_status()


def demo_sessions(organization_id: int, project_id: int) -> list[FixtureSession]:
    """A handful of sessions covering every status, two users and a feature flag."""
    now = datetime.now(UTC)
    sessions = []
    for index, (status, errors, user_id, flag) in enumerate(
        [
            ("exited", 0, "cust-4217", "false"),
            ("exited", 2, "cust-4217", "true"),
            ("crashed", 1, "cust-4217", "true"),
            ("exited", 0, "cust-1001", "false"),
            ("abnormal", 0, "cust-1001", "false"),
            ("ok", 0, "cust-1001", "true"),
        ]
    ):
        sessions.append(
            FixtureSession(
                organization_id=organization_id,
                project_id=project_id,
                started=now - timedelta(hours=6 - index),
                status=status,
                errors=errors,
                user={"id": user_id, "email": f"{user_id}@example.com"},
                attributes={
                    "flags.new_checkout": flag,
                    "browser.name": "Safari" if flag == "true" else "Chrome",
                    "os.name": "macOS",
                    "user.geo.country_code": "DE",
                },
            )
        )
    return sessions


def main(argv: Sequence[str] | None = None) -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--organization-id", type=int, required=True)
    parser.add_argument("--project-id", type=int, required=True)
    parser.add_argument(
        "--http", action="store_true", help="insert through Snuba's test endpoint, not Kafka"
    )
    args = parser.parse_args(argv)

    sessions = demo_sessions(args.organization_id, args.project_id)
    items = [item for session in sessions for item in build_session_items(session)]
    (insert_into_snuba if args.http else produce_to_kafka)(items)
    for session in sessions:
        sys.stdout.write(
            f"{session.session_id} {session.status} {(session.user or {}).get('id')}\n"
        )


if __name__ == "__main__":
    from sentry.runner import configure

    configure()
    main()
