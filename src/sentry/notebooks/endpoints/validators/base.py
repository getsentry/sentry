from __future__ import annotations

from typing import Any, TypeVar

from rest_framework import serializers
from rest_framework.fields import empty
from rest_framework.utils.serializer_helpers import ReturnDict

from sentry.api.serializers.rest_framework.base import (
    _record_key_case_metric,
    camel_to_snake_case,
    snake_to_camel_case,
)

# The type that `save()` returns. Validators that do not save keep the default.
InstanceT = TypeVar("InstanceT", default=None)


class StrictCamelSnakeValidator(serializers.Serializer[InstanceT]):
    """
    Camel-case API fields while preserving keys inside JSON objects.

    Unknown fields are rejected rather than silently dropped, so a typo'd field
    name fails loudly instead of being ignored.
    """

    def __init__(self, instance: Any = None, data: Any = empty, **kwargs: Any) -> None:
        if isinstance(data, dict):
            _record_key_case_metric(type(self).__name__, data)
            converted: dict[str, Any] = {}
            for key, value in data.items():
                converted_key = camel_to_snake_case(key)
                if converted_key in converted:
                    raise serializers.ValidationError(
                        {key: f"{key} collides with {converted_key}; pass only one value."}
                    )
                converted[converted_key] = value
            data = converted
        super().__init__(instance=instance, data=data, **kwargs)

    @property
    def errors(self) -> ReturnDict[Any, Any]:
        # Only top-level keys are converted, mirroring __init__: those are this
        # serializer's snake_case field names. Nested keys belong to JSON
        # payloads or nested camelCase contracts and are already correct —
        # converting them would flatten them, since snake_to_camel_case
        # lowercases its first word ("schemaVersion" -> "schemaversion").
        errors = super().errors
        return ReturnDict(
            {snake_to_camel_case(key): value for key, value in errors.items()},
            serializer=self,
        )

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError({field: "Unknown field." for field in unknown})
        return super().to_internal_value(data)


class WriterConversationIdField(serializers.CharField):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_length=255, trim_whitespace=False, **kwargs)

    def to_internal_value(self, data: object) -> str:
        if not isinstance(data, str):
            self.fail("invalid")
        if not data.strip():
            self.fail("blank")
        return super().to_internal_value(data)


def normalize_workflow_writer(attrs: dict[str, Any]) -> dict[str, Any]:
    numeric = "writer_run_id" in attrs
    conversation = "writer_conversation_id" in attrs
    if numeric == conversation:
        raise serializers.ValidationError({"detail": "Send writerRunId or writerConversationId."})
    if conversation:
        attrs["writer_run_id"] = attrs.pop("writer_conversation_id")
    return attrs


class WorkflowWriterMutationValidator(StrictCamelSnakeValidator[None]):
    writer_run_id = serializers.IntegerField(
        min_value=1,
        max_value=2**63 - 1,
        required=False,
        help_text="Registered Explorer writer for the workflow.",
    )
    writer_conversation_id = WriterConversationIdField(
        required=False, help_text="Registered harness writer for the workflow."
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        return normalize_workflow_writer(attrs)


class NotebookVersionValidator(StrictCamelSnakeValidator[InstanceT]):
    notebook_version = serializers.IntegerField(
        min_value=1,
        help_text="Current notebook version from the latest detail response. Stale versions return 409.",
    )
