from __future__ import annotations

import re
from typing import Any, Literal

from rest_framework import serializers

from sentry.notebooks.contracts import (
    ActionPayloadSerializer,
    RelaxedContractSerializer,
    StrictCharField,
    StrictContractSerializer,
)


class StrictIntegerField(serializers.IntegerField):
    """An integer that rejects the numeric strings DRF would otherwise parse."""

    def to_internal_value(self, data: Any) -> int:
        if isinstance(data, bool) or not isinstance(data, int):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictFloatField(serializers.FloatField):
    """A number that rejects the booleans and numeric strings DRF would coerce."""

    def to_internal_value(self, data: Any) -> float:
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictBooleanField(serializers.BooleanField):
    def to_internal_value(self, data: Any) -> bool:
        if not isinstance(data, bool):
            self.fail("invalid", input=data)
        return data


class OptionalStrictCharField(StrictCharField):
    def __init__(self, max_length: int, **kwargs: Any) -> None:
        kwargs.setdefault("required", False)
        kwargs.setdefault("allow_null", True)
        kwargs.setdefault("allow_blank", True)
        super().__init__(max_length=max_length, **kwargs)


ACTION_REQUEST_KEY_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
ANCHOR_TYPES = ("block", "hypothesis")


def _payload_serializer(action: Any) -> type[ActionPayloadSerializer] | None:
    from sentry.notebooks.services.action_kinds import get_action_kind

    kind = action.get("kind") if isinstance(action, dict) else None
    action_kind = get_action_kind(kind) if isinstance(kind, str) else None
    return action_kind.payload_serializer if action_kind is not None else None


class ActionRequestAnchorSerializer(StrictContractSerializer):
    type = serializers.ChoiceField(choices=ANCHOR_TYPES)
    id = StrictCharField(max_length=128)


class ActionSuggestionSerializer(RelaxedContractSerializer):
    key = StrictCharField(max_length=64)
    title = StrictCharField(max_length=200)
    rationale = StrictCharField(max_length=1_000)
    impact = OptionalStrictCharField(1_000)
    primary = StrictBooleanField(required=False, default=False)
    anchor = ActionRequestAnchorSerializer(required=False, allow_null=True, default=None)
    action = serializers.JSONField(required=False, allow_null=True, default=None)

    def validate_key(self, value: str) -> str:
        if ACTION_REQUEST_KEY_PATTERN.fullmatch(value) is None:
            raise serializers.ValidationError("Must be a lowercase slug.")
        return value

    def validate_action(self, value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        serializer_cls = _payload_serializer(value)
        if serializer_cls is None:
            raise serializers.ValidationError("Unknown action kind.")
        validator = serializer_cls(data=value)
        if not validator.is_valid():
            raise serializers.ValidationError(validator.errors)
        return dict(validator.validated_data)


def trim_action_request(item: Any) -> Any:
    action = item.get("action") if isinstance(item, dict) else None
    serializer_cls = _payload_serializer(action)
    if serializer_cls is None or not isinstance(action, dict):
        return item
    return {**item, "action": serializer_cls.trim(action)}


# Why Seer dropped a re-run it held.
RerunSkipReason = Literal["run_cancelled", "run_failed", "provider_not_connected"]
