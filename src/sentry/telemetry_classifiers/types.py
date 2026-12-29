from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from django.db import models

from sentry import features
from sentry.features.base import OrganizationFeature
from sentry.models.organization import Organization
from sentry.telemetry_classifiers.processors import Processor


class Dataset(models.TextChoices):
    CONVERSATION = "conversation", "Conversation"
    TRACE_SPANS = "trace_spans", "Trace spans"


class TelemetryClassifierOutputType(models.TextChoices):
    # Binary question. Returns the probability of a "yes" response.
    BINARY = "binary", "Binary"

    # Selects a named option. Returns the winner, option probabilities, and confidence.
    CHOICE = "choice", "Multiple choice"

    # Rates input against an ordered rubric. Returns a probability-weighted score.
    SCORE = "score", "Score"


class TelemetryClassifierStatus(models.TextChoices):
    DISABLED = "disabled", "Disabled"
    ENABLED = "enabled", "Enabled"


class PrebuiltClassifierAvailability(Enum):
    # Only offered to organizations and users with the classifier's feature flag.
    EXPERIMENTAL = "experimental"

    # Offered to everyone.
    RELEASED = "released"

    # No longer offered, but existing classifiers keep running.
    DEPRECATED = "deprecated"


@dataclass(frozen=True)
class PrebuiltClassifier:
    key: str  # The exact Seer classifier model ID. Prompts live in Seer.
    dataset: Dataset
    output_type: TelemetryClassifierOutputType
    name: str
    description: str
    # Suggested result attribute name, without RESULT_ATTRIBUTE_PREFIX. Customers can change it.
    result_attribute: str
    # Turns loaded spans into what the model sees. See processors.py.
    processor: Processor
    # Only set for binary classifiers.
    binary_threshold: float | None = None
    availability: PrebuiltClassifierAvailability = PrebuiltClassifierAvailability.EXPERIMENTAL

    def __post_init__(self) -> None:
        if self.availability is PrebuiltClassifierAvailability.EXPERIMENTAL:
            features.add(self.build_visible_feature_name(), OrganizationFeature, True)

    def build_visible_feature_name(self) -> str:
        return f"organizations:classifier-{self.key.replace('_', '-')}-visible"

    def is_visible(self, organization: Organization, actor: Any) -> bool:
        """Whether new classifiers can use this. Existing ones run regardless."""
        if self.availability is PrebuiltClassifierAvailability.EXPERIMENTAL:
            return features.has(self.build_visible_feature_name(), organization, actor=actor)
        return self.availability is PrebuiltClassifierAvailability.RELEASED


@dataclass(frozen=True)
class ResolvedDefinition:
    """An executable classifier definition, resolved from its persisted configuration."""

    # Seer classifier model ID.
    key: str
    dataset: Dataset
    output_type: TelemetryClassifierOutputType
    binary_threshold: float | None
    processor: Processor
    # Only set for custom classifiers. Prebuilt classifiers have their question in Seer.
    question: dict[str, Any] | None = None


# A JSON-serializable telemetry item to classify. Datasets decide what it contains.
type Event = dict[str, Any]


@dataclass(frozen=True)
class PreparedInput:
    """Events to classify, oldest first."""

    events: tuple[Event, ...]
    # Older events were left out to fit MAX_INPUT_CHARS.
    truncated: bool


@dataclass(frozen=True)
class TelemetryInput:
    """One entity's telemetry, loaded for classification."""

    # Oldest first. A processor turns them into the model's input.
    events: list[Event]
    # Loading hit its limits, so some telemetry is missing or shortened.
    truncated: bool
    # Where the result is written in EAP, taken from the newest span.
    trace_id: str
    timestamp: datetime
    client_sample_rate: float
    conversation_id: str | None
    # Attributes of the newest span copied onto the result, by EAP attribute name, so results can be
    # filtered and grouped like the telemetry they were classified from.
    copied_attributes: Mapping[str, str]
