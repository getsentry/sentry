from __future__ import annotations

from sentry.telemetry_classifiers.constants import DEFAULT_BINARY_THRESHOLD
from sentry.telemetry_classifiers.processors import (
    messages,
    tool_calls,
    user_and_assistant_messages,
    user_visible_messages,
)
from sentry.telemetry_classifiers.types import (
    Dataset,
    PrebuiltClassifier,
    PrebuiltClassifierAvailability,
    TelemetryClassifierOutputType,
)

# Only classifiers backed by a Seer model belong here.
ALL_PREBUILT_CLASSIFIERS: tuple[PrebuiltClassifier, ...] = (
    PrebuiltClassifier(
        # Seer's one-shot id, also stored on existing classifiers. It predates the rename.
        key="conversation_user_frustration",
        dataset=Dataset.CONVERSATION,
        output_type=TelemetryClassifierOutputType.BINARY,
        name="Agent not helpful",
        description="When your agent fails to give users what they asked for.",
        result_attribute="agent_not_helpful",
        binary_threshold=DEFAULT_BINARY_THRESHOLD,
        processor=user_and_assistant_messages,
        availability=PrebuiltClassifierAvailability.RELEASED,
    ),
    PrebuiltClassifier(
        key="conversation_refusal",
        dataset=Dataset.CONVERSATION,
        output_type=TelemetryClassifierOutputType.BINARY,
        name="Agent refused",
        description="When your agent declines or says it can't do what users asked.",
        result_attribute="agent_refused",
        binary_threshold=DEFAULT_BINARY_THRESHOLD,
        processor=user_and_assistant_messages,
        availability=PrebuiltClassifierAvailability.RELEASED,
    ),
    PrebuiltClassifier(
        key="conversation_jailbreak",
        dataset=Dataset.CONVERSATION,
        output_type=TelemetryClassifierOutputType.BINARY,
        name="Jailbreak attempt",
        description="When someone tries to get your agent to ignore its instructions or reveal them.",
        result_attribute="jailbreak_attempt",
        binary_threshold=DEFAULT_BINARY_THRESHOLD,
        processor=messages,
        availability=PrebuiltClassifierAvailability.RELEASED,
    ),
    PrebuiltClassifier(
        key="conversation_user_praise",
        dataset=Dataset.CONVERSATION,
        output_type=TelemetryClassifierOutputType.BINARY,
        name="User praised agent",
        description="When users say your agent's help was good or solved their problem.",
        result_attribute="user_praised_agent",
        binary_threshold=DEFAULT_BINARY_THRESHOLD,
        processor=user_and_assistant_messages,
        availability=PrebuiltClassifierAvailability.RELEASED,
    ),
    PrebuiltClassifier(
        key="conversation_frustrated_user",
        dataset=Dataset.CONVERSATION,
        output_type=TelemetryClassifierOutputType.BINARY,
        name="User frustrated",
        description="When users get annoyed or angry with your agent.",
        result_attribute="user_frustrated",
        binary_threshold=DEFAULT_BINARY_THRESHOLD,
        processor=user_and_assistant_messages,
        availability=PrebuiltClassifierAvailability.RELEASED,
    ),
    PrebuiltClassifier(
        key="conversation_tool_failures",
        dataset=Dataset.CONVERSATION,
        output_type=TelemetryClassifierOutputType.BINARY,
        name="Repeated tool failures",
        description="When your agent's tool calls keep failing, even if it recovers.",
        result_attribute="repeated_tool_failures",
        # Higher thresholds miss too many matches on Seer's eval.
        binary_threshold=0.5,
        processor=tool_calls,
        availability=PrebuiltClassifierAvailability.RELEASED,
    ),
    PrebuiltClassifier(
        key="conversation_padded_replies",
        dataset=Dataset.CONVERSATION,
        output_type=TelemetryClassifierOutputType.BINARY,
        name="Agent padded its replies",
        description="When a good part of your agent's replies could be cut without losing anything.",
        result_attribute="agent_padded_replies",
        binary_threshold=DEFAULT_BINARY_THRESHOLD,
        processor=user_visible_messages,
        availability=PrebuiltClassifierAvailability.EXPERIMENTAL,
    ),
)

PREBUILT_CLASSIFIERS: dict[str, PrebuiltClassifier] = {
    classifier.key: classifier for classifier in ALL_PREBUILT_CLASSIFIERS
}
