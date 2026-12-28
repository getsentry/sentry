"""Classifier verdicts as rows of the session they are about.

A classifier's result is an enrichment row (`results.write_result`), which EAP can't join to the
session rows that the sessions dataset groups, rates and searches. So a verdict about a
conversation that happened in a session is also written as one more row of that session
(`TRACE_ITEM_TYPE_USER_SESSION`), carrying:

- `classifier.<attribute>`: `"true"` when the classifier matched, else `"false"`, so
  `classifier.user_frustrated:true` is a session filter, group-by and health marker;
- `classifier.name`, `.label`, `.probability`, `.threshold`, `.matched`, `.polarity`, `.model`,
  `.evidence` and `.span_id`: what the UI shows of the verdict, and where it goes in the timeline;
- `gen_ai.conversation.id` and `gen_ai.request.model`;
- the session's own attributes from its latest row (release, user, OS, flags, ...), so a filter like
  `classifier.user_frustrated:true release:x` matches on one row, and verdicts count per user.

With `organizations:sessions-v2-ingest`, a verdict row is billed like the session items Relay
writes: one `SESSION_ITEM` counted against the same quotas before it is written, an `ACCEPTED`
outcome from Snuba once it is stored, and a `RATE_LIMITED` outcome, and no row, when a quota is
exhausted.

The row has no `session.status` or `session.end_reason`, so a session's status and whether it
ended are what its own rows say: EAP's `last()` and `collect_unique()` skip rows without them.
Its start, errors and duration are the latest row's, which never moves `min()` or `max()`. See
`sentry.search.eap.sessions.classifiers` for the query side.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone
from google.protobuf.timestamp_pb2 import Timestamp
from sentry_protos.snuba.v1.endpoint_trace_items_pb2 import ExportTraceItemsRequest
from sentry_protos.snuba.v1.request_common_pb2 import RequestMeta, TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ComparisonFilter, TraceItemFilter

from sentry import features, options, quotas
from sentry.constants import SESSION_ITEM_DATA_CATEGORY, DataCategory
from sentry.search.eap.rpc_utils import anyvalue_to_python
from sentry.snuba.referrer import Referrer
from sentry.telemetry_classifiers.eap.producer import (
    EnrichmentAttributeValue,
    produce_enrichment_attributes,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.processors import tool_calls
from sentry.telemetry_classifiers.types import Event, ResolvedDefinition, TelemetryInput
from sentry.utils import json, metrics
from sentry.utils.outcomes import Outcome, track_outcome
from sentry.utils.snuba_rpc import export_logs_rpc

logger = logging.getLogger(__name__)

CLASSIFIER_PREFIX = "classifier."
# Set on every verdict row: `has:classifier.*` is `has:classifier.name`.
CLASSIFIER_NAME = "classifier.name"
CLASSIFIER_MATCHED = "classifier.matched"
# What produced the verdict. Local development's rule-based stand-ins say so, and the UI badges
# them, so they are never mistaken for Seer's models.
MODEL_SEER = "seer"
MODEL_LOCAL_RULES = "local-rules"
# Classifiers whose match is good news; every other match marks the session.
POSITIVE_CLASSIFIERS = frozenset({"conversation_user_praise"})

# Session attributes a verdict row never copies: the session's status and how it ended are what
# its own rows say, read as the latest or every status. Its start, errors and duration are
# copied: they only grow (min, max) and a filter on a verdict needs them to sort and show it.
_NOT_COPIED = frozenset(
    {
        "session.status",
        "session.init",
        "session.end_reason",
        "session.sequence",
        "session.abnormal_mechanism",
    }
)
# How far back the session's latest row is read.
_SESSION_LOOKBACK = timedelta(days=8)
# Rows of the session read to find its latest.
_MAX_SESSION_ROWS = 200
# The evidence is cut to this many characters of JSON.
MAX_EVIDENCE_CHARS = 1_000
# Failed tool calls listed as evidence.
MAX_EVIDENCE_CALLS = 5
_OK_TOOL_STATUSES = frozenset({"", "ok", "unknown"})
# Gates session items, and their billing, in Relay and here.
SESSIONS_V2_INGEST = "organizations:sessions-v2-ingest"


def verdict_attribute(result_attribute: str) -> str:
    return f"{CLASSIFIER_PREFIX}{result_attribute}"


def _model_label() -> str:
    if options.get("telemetry-classifiers.fake-inference.enabled"):
        return MODEL_LOCAL_RULES
    return MODEL_SEER


def _failed_tool_spans(spans: Sequence[Event]) -> list[Event]:
    return [
        span
        for span in spans
        if span.get("gen_ai.operation.type") == "tool"
        and str(span.get("span.status") or "").lower() not in _OK_TOOL_STATUSES
    ]


def _last_user_turn(spans: Sequence[Event]) -> Event | None:
    """The newest span with input messages: the turn a conversation-level verdict is about."""
    for span in reversed(spans):
        if span.get("gen_ai.input.messages"):
            return span
    return None


def _span_with_text(spans: Sequence[Event], excerpt: str) -> Event | None:
    """The first span whose messages hold the excerpt, ignoring the ellipses around it."""
    needle = excerpt.strip("…").strip()[:60]
    if not needle:
        return None
    for span in spans:
        for attribute in ("gen_ai.input.messages", "gen_ai.output.messages"):
            if needle in str(span.get(attribute) or ""):
                return span
    return None


def build_evidence(
    source: TelemetryInput,
    definition: ResolvedDefinition,
    matched: bool,
    model_evidence: Mapping[str, Any] | None,
) -> tuple[dict[str, Any] | None, Event | None]:
    """What a verdict is about, and the span it goes on in the session's timeline.

    A classifier of tool calls is about the failed ones, read from the loaded spans whatever
    answered. A message excerpt only comes from a model that returns one (the local rules do;
    Seer's binary models don't), else the verdict is about the conversation's newest user turn.
    """
    spans = source.events
    failed = _failed_tool_spans(spans)
    model_kind = model_evidence.get("kind") if model_evidence else None
    if definition.processor is tool_calls:
        if not matched and not failed:
            return None, spans[-1] if spans else None
        calls = [
            {
                "spanId": span.get("span_id") or "",
                "tool": span.get("gen_ai.tool.name") or "",
                "status": span.get("span.status") or "",
            }
            for span in failed[:MAX_EVIDENCE_CALLS]
        ]
        evidence: dict[str, Any] = {"kind": "tool_calls", "calls": calls, "total": len(failed)}
        return evidence, failed[-1] if failed else (spans[-1] if spans else None)
    if model_evidence and model_kind == "message":
        excerpt = str(model_evidence.get("excerpt") or "")
        span = _span_with_text(spans, excerpt) or _last_user_turn(spans)
        return {
            "kind": "message",
            "role": model_evidence.get("role") or "user",
            "excerpt": excerpt,
        }, span
    span = _last_user_turn(spans) or (spans[-1] if spans else None)
    return ({"kind": "conversation"} if matched else None), span


def _evidence_json(evidence: Mapping[str, Any] | None) -> str | None:
    if evidence is None:
        return None
    encoded = json.dumps(evidence)
    if len(encoded) <= MAX_EVIDENCE_CHARS:
        return encoded
    # Too long: shorten the excerpt or the calls until it fits.
    shortened = dict(evidence)
    if "excerpt" in shortened:
        shortened["excerpt"] = str(shortened["excerpt"])[: MAX_EVIDENCE_CHARS // 2] + "…"
    if "calls" in shortened:
        shortened["calls"] = shortened["calls"][:2]
    return json.dumps(shortened)[:MAX_EVIDENCE_CHARS]


def _model(spans: Sequence[Event]) -> str | None:
    for span in reversed(spans):
        if model := span.get("gen_ai.request.model"):
            return str(model)
    return None


def _scalar(value: Any) -> EnrichmentAttributeValue | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and value:
        return value
    return None


def fetch_session_attributes(
    classifier: TelemetryClassifier, session_id: str, at: datetime
) -> tuple[dict[str, EnrichmentAttributeValue], float] | None:
    """The session's latest row's attributes to copy onto a verdict row, and its sequence. None
    when the session has no rows (yet): a verdict about it is still written, without them."""
    project = classifier.project
    end = min(at + timedelta(days=1), timezone.now())
    request = ExportTraceItemsRequest(
        meta=RequestMeta(
            organization_id=project.organization_id,
            project_ids=[project.id],
            referrer=Referrer.TELEMETRY_CLASSIFIERS_SESSION_ATTRIBUTES.value,
            start_timestamp=_timestamp(at - _SESSION_LOOKBACK),
            end_timestamp=_timestamp(end),
            trace_item_type=TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
        ),
        limit=_MAX_SESSION_ROWS,
        filter=TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.session_id", type=AttributeKey.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str=session_id),
            )
        ),
    )
    try:
        response = export_logs_rpc(request)
    except Exception:
        logger.exception(
            "telemetry_classifiers.session_attributes_failed",
            extra={"classifier_id": classifier.id},
        )
        return None
    rows = []
    for item in response.trace_items:
        row = {key: anyvalue_to_python(value) for key, value in item.attributes.items()}
        # Earlier verdicts are rows of the session too, and Relay's bucket rows aren't sessions.
        if "session.status" in row:
            rows.append(row)
    if not rows:
        return None
    latest = max(rows, key=lambda row: float(row.get("session.sequence") or 0))
    copied = {}
    for key, value in latest.items():
        if key in _NOT_COPIED or key.startswith((CLASSIFIER_PREFIX, "sentry._internal")):
            continue
        if (scalar := _scalar(value)) is not None:
            copied[key] = scalar
    return copied, float(latest.get("session.sequence") or 0)


def _timestamp(value: datetime) -> Timestamp:
    timestamp = Timestamp()
    timestamp.FromDatetime(value)
    return timestamp


def _retention_days(classifier: TelemetryClassifier) -> int:
    category = SESSION_ITEM_DATA_CATEGORY or DataCategory.SPAN
    return (
        quotas.backend.get_event_retention(
            organization=classifier.project.organization, category=category
        )
        or 30
    )


def _billed_category(classifier: TelemetryClassifier) -> DataCategory | None:
    """The category a verdict row is billed as, or None when it isn't billed."""
    if SESSION_ITEM_DATA_CATEGORY is None:
        return None
    if not features.has(SESSIONS_V2_INGEST, classifier.project.organization):
        return None
    return SESSION_ITEM_DATA_CATEGORY


def _consume_quota(classifier: TelemetryClassifier, category: DataCategory) -> bool:
    """Counts one verdict row against the project's quotas. Returns whether it may be written;
    when it may not, its rate limited outcome is emitted."""
    project = classifier.project
    reason = quotas.backend.consume(project, category, quantity=1)
    if reason is None:
        return True
    track_outcome(
        org_id=project.organization_id,
        project_id=project.id,
        key_id=None,
        outcome=Outcome.RATE_LIMITED,
        reason=reason,
        timestamp=timezone.now(),
        category=category,
        quantity=1,
    )
    metrics.incr("telemetry_classifiers.session_verdict.rate_limited")
    return False


def write_session_verdict(
    classifier: TelemetryClassifier,
    definition: ResolvedDefinition,
    entity_id: str,
    source: TelemetryInput,
    probability: float,
    model_evidence: Mapping[str, Any] | None = None,
) -> bool:
    """Write the verdict as a row of the session the classified conversation happened in.

    Returns whether a row was written: not without a session id, nor for non-binary classifiers,
    nor when the session item quota is exhausted. Retries and re-runs for the same newest span
    replace the same row, but each is counted and billed again.
    """
    if source.session_id is None or definition.binary_threshold is None:
        return False

    billed_category = _billed_category(classifier)
    if billed_category is not None and not _consume_quota(classifier, billed_category):
        return False

    threshold = definition.binary_threshold
    matched = probability >= threshold
    evidence, span = build_evidence(source, definition, matched, model_evidence)
    session = fetch_session_attributes(classifier, source.session_id, source.timestamp)
    copied, sequence = session if session is not None else ({}, 0.0)

    attributes: dict[str, EnrichmentAttributeValue] = {
        **copied,
        **source.copied_attributes,
        verdict_attribute(classifier.result_attribute): "true" if matched else "false",
        CLASSIFIER_NAME: classifier.result_attribute,
        "classifier.label": classifier.name,
        "classifier.probability": probability,
        "classifier.threshold": threshold,
        CLASSIFIER_MATCHED: "true" if matched else "false",
        "classifier.polarity": (
            "positive" if definition.key in POSITIVE_CLASSIFIERS else "negative"
        ),
        "classifier.model": _model_label(),
        "classifier.id": str(classifier.id),
        # After the session's latest row, so last(x, session.sequence) reads the verdict where the
        # session's rows don't have x, and never ahead of a later row of the session.
        "session.sequence": sequence + 1 if sequence else 0,
    }
    if source.conversation_id:
        attributes["gen_ai.conversation.id"] = source.conversation_id
    if (model := _model(source.events)) is not None:
        attributes["gen_ai.request.model"] = model
    if (evidence_json := _evidence_json(evidence)) is not None:
        attributes["classifier.evidence"] = evidence_json
    if span is not None and span.get("span_id"):
        attributes["classifier.span_id"] = str(span["span_id"])

    produce_enrichment_attributes(
        classifier.project,
        idempotency_key=f"{classifier.id}:{entity_id}:{source.timestamp.isoformat()}",
        trace_id=source.trace_id,
        timestamp=source.timestamp,
        retention_days=_retention_days(classifier),
        attributes=attributes,
        conversation_id=source.conversation_id,
        session_id=source.session_id,
        client_sample_rate=source.client_sample_rate,
        item_type=TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
        billed_category=billed_category,
    )
    metrics.incr(
        "telemetry_classifiers.session_verdict",
        tags={
            "matched": matched,
            "has_session_row": session is not None,
            "billed": billed_category is not None,
        },
    )
    return True
