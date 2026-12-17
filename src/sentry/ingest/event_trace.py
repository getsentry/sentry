"""
Gives every ingested event one trace of its own in Sentry's internal telemetry.

The trace ID is the event ID, so each step of the pipeline finds the trace from
the event alone and nothing has to travel with the Kafka message. The sampling
random number also comes from the event ID, so all steps that sample with the
same rate keep the same events, and a step with a lower rate keeps a subset.
Relay uses the same rule, see `event_trace_sample_rand` in relay-log.
"""

import uuid

import sentry_sdk
from sentry_sdk import traces


def event_trace_headers(event_id: str) -> dict[str, str]:
    """
    Trace headers that put a task into the trace of the event. The task becomes
    a child of the current span when that span is in the trace already, and a
    root of the trace otherwise. Empty for an event ID that is not a UUID, which
    leaves the receiver on a trace of its own.
    """
    try:
        trace_id = uuid.UUID(event_id).hex
    except ValueError:
        return {}

    span = traces.get_current_span()
    traceparent = sentry_sdk.get_traceparent()
    if span is not None and traceparent and getattr(span, "trace_id", None) == trace_id:
        return {"sentry-trace": traceparent}

    # The SDK sends an incoming baggage on unchanged as the dynamic sampling
    # context of its spans, and Relay drops spans whose context has no trace ID
    # or no public key.
    sample_rand = (int(trace_id[:8], 16) * 1_000_000 >> 32) / 1_000_000
    baggage = f"sentry-trace_id={trace_id},sentry-sample_rand={sample_rand:.6f}"
    dsn = sentry_sdk.get_client().parsed_dsn
    if dsn is not None:
        baggage += f",sentry-public_key={dsn.public_key}"
    return {"sentry-trace": trace_id, "baggage": baggage}


def continue_event_trace(event_id: str) -> None:
    """Spans started after this call belong to the trace of the event."""
    traces.continue_trace(event_trace_headers(event_id))
