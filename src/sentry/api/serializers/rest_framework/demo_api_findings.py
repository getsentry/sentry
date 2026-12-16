from __future__ import annotations

from rest_framework import serializers


class DemoPaginationSerializer(serializers.Serializer):
    per_page = serializers.IntegerField(min_value=1, max_value=100, required=False)
