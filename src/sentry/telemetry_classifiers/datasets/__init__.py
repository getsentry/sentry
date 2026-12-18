from __future__ import annotations

from sentry.telemetry_classifiers.datasets.base import ClassifierDataset
from sentry.telemetry_classifiers.datasets.conversations import ConversationDataset
from sentry.telemetry_classifiers.datasets.traces import TraceDataset
from sentry.telemetry_classifiers.types import Dataset

DATASETS: dict[str, ClassifierDataset] = {
    Dataset.CONVERSATION: ConversationDataset(),
    Dataset.TRACE_SPANS: TraceDataset(),
}
