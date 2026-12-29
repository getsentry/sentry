from __future__ import annotations

from typing import Any, NotRequired, Required, TypedDict

from sentry_kafka_schemas.schema_types.ingest_spans_v1 import (
    SpanEvent,
    _FileColonIngestSpansFullStopV1FullStopSchemaFullStopJsonNumberSignDefinitionsAttributevalue,
    _FileColonIngestSpansFullStopV1FullStopSchemaFullStopJsonNumberSignDefinitionsAttributevalueType,
)

# Ideally this would be fully aligned with sentry_kafka_schemas, but many mutations
# happen in the ingestion pipeline (adding new attributes and removing required
# ones) and it's not clear we want to fully couple those types yet.


class Span(TypedDict, total=False):
    span_id: Required[str]
    start_timestamp: Required[float]
    timestamp: Required[float]

    op: str
    description: str
    hash: str
    parent_span_id: str
    project_id: int
    organization_id: int
    data: dict[str, Any] | None
    tags: dict[str, Any] | None
    sentry_tags: SentryTags


# Extend `SpanEvent` both to include `hash` (added by `SpanGroupingResults.write_to_spans` in the
# segments consumer's `_enrich_spans` helper before issue detection runs) and to rename it so it's
# clear these are *not* spans from transaction events, but in fact the exact opposite - spans
# from segments produced by the span buffer rather than from events.
class StandaloneSpan(SpanEvent):
    hash: NotRequired[str]


# Alias these because... jeez
Attribute = (
    _FileColonIngestSpansFullStopV1FullStopSchemaFullStopJsonNumberSignDefinitionsAttributevalue
)
AttributeType = (
    _FileColonIngestSpansFullStopV1FullStopSchemaFullStopJsonNumberSignDefinitionsAttributevalueType
)

#: Sentry tags used in performance issue detection.
#:
#: This definition is used to shim sentry_tags for spans in process_segments.
#:
#: Once performance issue detection is only called from process_segments,
#: (not from event_manager), the performance issues code can be refactored to access
#: span attributes instead of sentry_tags.
SentryTags = TypedDict(
    "SentryTags",
    {
        "description": str,
        "environment": str,
        "group": str,
        "platform": str,
        "release": str,
        "sdk.name": str,
        "system": str,
    },
    total=False,
)
