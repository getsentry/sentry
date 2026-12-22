from __future__ import annotations

from typing import Any

from rest_framework import serializers

from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal
from sentry.models.project import Project


class SeriesQuerySerializer(serializers.Serializer[dict[str, Any]]):
    """Shared query params that identify one of a project's anomaly detection series."""

    environment = serializers.CharField(required=False, allow_blank=True, default="")
    signal = serializers.ChoiceField(choices=[s.value for s in Signal])
    metric = serializers.ChoiceField(choices=[m.value for m in Metric])
    # Matched exactly, and a collected value can start or end with whitespace.
    dimensionValue = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=False
    )

    def series_key(self, project: Project) -> SeriesKey:
        """The project's series that the validated params identify."""
        params = self.validated_data
        return SeriesKey(
            project.id,
            params["environment"],
            Signal(params["signal"]),
            Metric(params["metric"]),
            params["dimensionValue"],
        )
