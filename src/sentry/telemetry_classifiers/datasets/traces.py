from __future__ import annotations

from datetime import timedelta

from sentry.snuba.referrer import Referrer
from sentry.telemetry_classifiers.datasets.base import ClassifierDataset
from sentry.telemetry_classifiers.processors import SPAN_SUMMARY_FIELDS
from sentry.telemetry_classifiers.types import Dataset


class TraceDataset(ClassifierDataset):
    """Traces: all spans that share a trace ID."""

    dataset = Dataset.TRACE_SPANS
    group_by = "trace"
    # A trace is classified once 5 minutes pass after its last span.
    cooldown = timedelta(minutes=5)
    lookback = timedelta(hours=1)
    event_columns = list(SPAN_SUMMARY_FIELDS)
    select_referrer = Referrer.TELEMETRY_CLASSIFIERS_TRACES_SELECT
    load_referrer = Referrer.TELEMETRY_CLASSIFIERS_TRACES_LOAD
