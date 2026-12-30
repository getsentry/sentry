from __future__ import annotations

from rest_framework import serializers


class DemoPaginationSerializer(serializers.Serializer):
    per_page = serializers.IntegerField(min_value=1, max_value=100, required=False)
    cursor = serializers.CharField(
        default="",
        allow_blank=True,
        trim_whitespace=False,
        help_text="Echoed back in the X-Demo-Cursor response header.",
    )
