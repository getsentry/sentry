from __future__ import annotations

from typing import Any

from rest_framework import serializers

from sentry.anomaly_detection.contracts import Metric, Signal


class SeriesQuerySerializer(serializers.Serializer[dict[str, Any]]):
    """Shared query params that identify one anomaly detection series."""

    # Non-positive IDs include get_projects' all-projects sentinel (-1); a series is one project.
    projectId = serializers.IntegerField(min_value=1)
    environment = serializers.CharField(required=False, allow_blank=True, default="")
    signal = serializers.ChoiceField(choices=[s.value for s in Signal])
    metric = serializers.ChoiceField(choices=[m.value for m in Metric])
    dimensionValue = serializers.CharField(required=False, allow_blank=True, default="")
