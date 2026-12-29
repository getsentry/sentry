from __future__ import annotations

import logging

import pydantic

from sentry.telemetry_classifiers.compiled_prompt import SeerDecisionPrompt
from sentry.telemetry_classifiers.constants import CUSTOM_CLASSIFIER_KEY, DEFAULT_BINARY_THRESHOLD
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.prebuilt import PREBUILT_CLASSIFIERS
from sentry.telemetry_classifiers.processors import user_and_assistant_messages
from sentry.telemetry_classifiers.types import Dataset, ResolvedDefinition

logger = logging.getLogger(__name__)


class InvalidClassifierDefinition(Exception):
    """The classifier's configuration can't be executed. The message is safe to show users."""


def resolve_prebuilt_definition(key: str, dataset: str) -> ResolvedDefinition:
    prebuilt = PREBUILT_CLASSIFIERS.get(key)
    if prebuilt is None:
        raise InvalidClassifierDefinition("This prebuilt classifier doesn't exist.")
    if prebuilt.dataset != dataset:
        raise InvalidClassifierDefinition("This prebuilt classifier doesn't support this dataset.")

    return ResolvedDefinition(
        key=prebuilt.key,
        dataset=prebuilt.dataset,
        output_type=prebuilt.output_type,
        binary_threshold=prebuilt.binary_threshold,
        processor=prebuilt.processor,
    )


def _resolve_custom_definition(classifier: TelemetryClassifier) -> ResolvedDefinition:
    if classifier.dataset != Dataset.CONVERSATION:
        raise InvalidClassifierDefinition("Custom classifiers don't support this dataset.")
    try:
        prompt = SeerDecisionPrompt.parse_obj(classifier.compiled_prompt)
    except pydantic.ValidationError as error:
        raise InvalidClassifierDefinition("This custom classifier can't run.") from error

    return ResolvedDefinition(
        key=CUSTOM_CLASSIFIER_KEY,
        dataset=Dataset.CONVERSATION,
        output_type=prompt.output_type,
        binary_threshold=DEFAULT_BINARY_THRESHOLD,
        processor=user_and_assistant_messages,
        question=prompt.question.dict(),
    )


def resolve_classifier_definition(classifier: TelemetryClassifier) -> ResolvedDefinition:
    """Resolve a persisted classifier into an executable definition.

    Raises InvalidClassifierDefinition for configurations that can't run. Makes no telemetry
    queries or model calls.
    """
    if classifier.prebuilt_classifier_key is None:
        return _resolve_custom_definition(classifier)

    return resolve_prebuilt_definition(classifier.prebuilt_classifier_key, classifier.dataset)


def has_valid_definition(classifier: TelemetryClassifier) -> bool:
    """Whether the classifier's definition resolves. Invalid ones are reported and hidden."""
    try:
        resolve_classifier_definition(classifier)
    except InvalidClassifierDefinition:
        logger.exception(
            "telemetry_classifiers.invalid_definition",
            extra={"classifier_id": classifier.id, "project_id": classifier.project_id},
        )
        return False
    return True
