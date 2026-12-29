from typing import Any

import pytest

from sentry.telemetry_classifiers.definitions import (
    InvalidClassifierDefinition,
    resolve_classifier_definition,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.processors import user_and_assistant_messages
from sentry.telemetry_classifiers.types import (
    Dataset,
    ResolvedDefinition,
    TelemetryClassifierOutputType,
    TelemetryClassifierStatus,
)
from sentry.testutils.cases import TestCase

COMPILED_PROMPT: dict[str, Any] = {
    "runner": "seer_decision",
    "version": 1,
    "question": {"type": "predicate", "instructions": "Return yes when the user is frustrated."},
}


class ResolveClassifierDefinitionTest(TestCase):
    def create_prebuilt(self, **kwargs: Any) -> TelemetryClassifier:
        return self.create_telemetry_classifier(
            project=self.project,
            prebuilt_classifier_key="conversation_user_frustration",
            natural_language_prompt=None,
            compiled_prompt=None,
            output_type=None,
            **kwargs,
        )

    def test_resolves_prebuilt_classifier(self) -> None:
        classifier = self.create_prebuilt()

        assert resolve_classifier_definition(classifier) == ResolvedDefinition(
            key="conversation_user_frustration",
            dataset=Dataset.CONVERSATION,
            output_type=TelemetryClassifierOutputType.BINARY,
            binary_threshold=0.8,
            processor=user_and_assistant_messages,
        )

    def create_custom(self, **kwargs: Any) -> TelemetryClassifier:
        return self.create_telemetry_classifier(
            project=self.project,
            prebuilt_classifier_key=None,
            natural_language_prompt="Is the user frustrated?",
            output_type=TelemetryClassifierOutputType.BINARY,
            **kwargs,
        )

    def test_resolves_custom_classifier(self) -> None:
        classifier = self.create_custom(compiled_prompt=COMPILED_PROMPT)

        assert resolve_classifier_definition(classifier) == ResolvedDefinition(
            key="telemetry_classifier_custom",
            dataset=Dataset.CONVERSATION,
            output_type=TelemetryClassifierOutputType.BINARY,
            binary_threshold=0.8,
            processor=user_and_assistant_messages,
            question=COMPILED_PROMPT["question"],
        )

    def test_rejects_custom_classifier_without_compiled_prompt(self) -> None:
        classifier = self.create_custom(
            compiled_prompt=None, status=TelemetryClassifierStatus.DISABLED
        )

        with pytest.raises(InvalidClassifierDefinition, match="can't run"):
            resolve_classifier_definition(classifier)

    def test_rejects_custom_classifier_on_unsupported_dataset(self) -> None:
        classifier = self.create_custom(
            compiled_prompt=COMPILED_PROMPT, dataset=Dataset.TRACE_SPANS
        )

        with pytest.raises(InvalidClassifierDefinition, match="don't support this dataset"):
            resolve_classifier_definition(classifier)

    def test_rejects_unknown_prebuilt_key(self) -> None:
        classifier = self.create_prebuilt()
        classifier.prebuilt_classifier_key = "user_frustration"

        with pytest.raises(InvalidClassifierDefinition, match="doesn't exist"):
            resolve_classifier_definition(classifier)

    def test_rejects_dataset_mismatch(self) -> None:
        classifier = self.create_prebuilt(dataset=Dataset.TRACE_SPANS)

        with pytest.raises(InvalidClassifierDefinition, match="doesn't support this dataset"):
            resolve_classifier_definition(classifier)
