"""Temporary labels from trying a classifier on recent telemetry before it's saved."""

from __future__ import annotations

from datetime import timedelta

from sentry.utils import json
from sentry.utils.redis import redis_clusters

# Long enough for people to come back to the results later in the day.
PREVIEW_TTL = timedelta(hours=24)


def save_preview_label(preview_id: str, entity_id: str, label: float | None) -> None:
    """Save an entity's label, or None when it couldn't be classified."""
    client = redis_clusters.get("default")
    client.hset(_labels_key(preview_id), entity_id, json.dumps(label))
    client.expire(_labels_key(preview_id), PREVIEW_TTL)


def get_preview_labels(preview_id: str) -> dict[str, float | None]:
    labels = redis_clusters.get("default").hgetall(_labels_key(preview_id))
    return {entity_id: json.loads(label) for entity_id, label in labels.items()}


def _labels_key(preview_id: str) -> str:
    return f"telemetry-classifiers:preview:{preview_id}:labels"
