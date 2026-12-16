from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.contrib.auth.models import AnonymousUser
from rest_framework import serializers

from sentry.api.serializers import Serializer, register
from sentry.timeseries_annotations.models import (
    AnnotationScope,
    AnnotationType,
    IntervalType,
    Severity,
    TimeseriesAnnotation,
)
from sentry.timeseries_annotations.rarity import rarity_score
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.viewer_context import ActorType

_INTERVAL_LABELS = dict(IntervalType.as_choices())
_SCOPE_LABELS = dict(AnnotationScope.as_choices())
_TYPE_LABELS = dict(AnnotationType.as_choices())
_SEVERITY_LABELS = dict(Severity.as_choices())

_SCOPE_BY_LABEL = {label: value for value, label in AnnotationScope.as_choices()}
_TYPE_BY_LABEL = {label: value for value, label in AnnotationType.as_choices()}
_SEVERITY_BY_LABEL = {label: value for value, label in Severity.as_choices()}
_INTERVAL_BY_LABEL = {label: value for value, label in IntervalType.as_choices()}


@register(TimeseriesAnnotation)
class TimeseriesAnnotationSerializer(Serializer):
    def serialize(
        self,
        obj: TimeseriesAnnotation,
        attrs: Mapping[Any, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> dict[str, Any]:
        if obj.created_by_id is not None:
            created_by = {"type": ActorType.USER, "id": str(obj.created_by_id)}
        elif obj.created_by_service_account_id is not None:
            created_by = {
                "type": ActorType.SERVICE_ACCOUNT,
                "id": str(obj.created_by_service_account_id),
            }
        else:
            created_by = None

        result: dict[str, Any] = {
            "id": str(obj.id),
            "organizationId": str(obj.organization_id),
            "projectId": str(obj.project_id) if obj.project_id is not None else None,
            "environmentId": (str(obj.environment_id) if obj.environment_id is not None else None),
            "startTimestamp": obj.start_timestamp,
            "endTimestamp": obj.end_timestamp,
            "intervalType": _INTERVAL_LABELS[obj.interval_type],
            "annotationType": _TYPE_LABELS[obj.annotation_type],
            "scope": _SCOPE_LABELS[obj.scope],
            "severity": _SEVERITY_LABELS[obj.severity],
            "pinned": obj.pinned,
            "title": obj.title,
            "description": obj.description,
            # Outage tags carry internal ids (the source incident id), so they are
            # never exposed in the response.
            "tags": None if obj.annotation_type == AnnotationType.SENTRY_OUTAGE else obj.tags,
            "createdBy": created_by,
            "createdByLabel": obj.created_by_label,
            "dateAdded": obj.date_added,
            "dateUpdated": obj.date_updated,
        }

        # Read-time rarity on GET list. Missing types score as count 0.
        rarity_counts = kwargs.get("rarity_counts")
        if rarity_counts is not None:
            result["rarityScore"] = rarity_score(rarity_counts.get(obj.annotation_type, 0))
            result["rarityWindowDays"] = kwargs["rarity_window_days"]

        return result


class TimeseriesAnnotationPostSerializer(serializers.Serializer):
    annotationType = serializers.ChoiceField(choices=sorted(_TYPE_BY_LABEL))
    intervalType = serializers.ChoiceField(choices=sorted(_INTERVAL_BY_LABEL), default="point")
    title = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)
    description = serializers.CharField()
    startTimestamp = serializers.DateTimeField()
    endTimestamp = serializers.DateTimeField(required=False, allow_null=True)
    scope = serializers.ChoiceField(choices=sorted(_SCOPE_BY_LABEL), default="global")
    severity = serializers.ChoiceField(choices=sorted(_SEVERITY_BY_LABEL), default="low")
    pinned = serializers.BooleanField(required=False, default=False)
    projectId = serializers.IntegerField(required=False, allow_null=True)
    tags = serializers.DictField(required=False, allow_null=True)

    def validate_annotationType(self, value: str) -> AnnotationType:
        return AnnotationType(_TYPE_BY_LABEL[value])

    def validate_intervalType(self, value: str) -> IntervalType:
        return IntervalType(_INTERVAL_BY_LABEL[value])

    def validate_scope(self, value: str) -> AnnotationScope:
        return AnnotationScope(_SCOPE_BY_LABEL[value])

    def validate_severity(self, value: str) -> Severity:
        return Severity(_SEVERITY_BY_LABEL[value])

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        start = attrs["startTimestamp"]
        end = attrs.get("endTimestamp")
        interval = attrs["intervalType"]
        if end is not None and end < start:
            raise serializers.ValidationError("endTimestamp must be at or after startTimestamp")
        if end is not None and end == start:
            if interval == IntervalType.RANGE:
                raise serializers.ValidationError(
                    "range annotation endTimestamp must be after startTimestamp"
                )
            attrs["endTimestamp"] = end = None
        if interval == IntervalType.POINT and end is not None:
            raise serializers.ValidationError("point annotation must not have an endTimestamp")
        return attrs


class TimeseriesAnnotationFilterSerializer(serializers.Serializer):
    id = serializers.IntegerField(required=False)
    tags = serializers.DictField(required=False)

    def validate_tags(self, value: dict[str, Any]) -> dict[str, Any]:
        if not value:
            raise serializers.ValidationError("must be non-empty")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if "id" not in attrs and "tags" not in attrs:
            raise serializers.ValidationError("must include id or tags")
        return attrs


class TimeseriesAnnotationPutSerializer(serializers.Serializer):
    filters = TimeseriesAnnotationFilterSerializer()
    title = serializers.CharField(required=False, allow_blank=True, max_length=200)
    description = serializers.CharField(required=False)
    severity = serializers.ChoiceField(choices=sorted(_SEVERITY_BY_LABEL), required=False)
    endTimestamp = serializers.DateTimeField(required=False, allow_null=True)

    def validate_severity(self, value: str) -> Severity:
        return Severity(_SEVERITY_BY_LABEL[value])

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not any(
            field in attrs for field in ("title", "description", "severity", "endTimestamp")
        ):
            raise serializers.ValidationError(
                "must include title, description, severity, or endTimestamp"
            )
        return attrs
