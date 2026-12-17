"""Temporary results of running a classifier on recent telemetry before it's saved.

A preview is one Redis key with what to run and one hash with a score per entity.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TypedDict

from sentry.utils import json
from sentry.utils.redis import redis_clusters

# Long enough for people to come back to the results later in the day.
PREVIEW_TTL = timedelta(hours=24)


class Preview(TypedDict):
    project_id: int
    dataset: str
    prebuilt_classifier_key: str


def create_preview(preview_id: str, preview: Preview) -> bool:
    """Store a preview unless its ID is taken, and return whether it was stored."""
    client = redis_clusters.get("default")
    if not client.set(_key(preview_id), json.dumps(preview), ex=PREVIEW_TTL, nx=True):
        return False
    # Scores expire after their preview, so an earlier one with this ID may have left some.
    client.delete(_scores_key(preview_id))
    return True


def get_preview(preview_id: str) -> Preview | None:
    value = redis_clusters.get("default").get(_key(preview_id))
    return json.loads(value) if value is not None else None


def save_preview_score(preview_id: str, entity_id: str, score: float | None) -> None:
    """Store an entity's score, or None when it couldn't be classified."""
    key = _scores_key(preview_id)
    with redis_clusters.get("default").pipeline() as pipeline:
        pipeline.hset(key, entity_id, json.dumps(score))
        pipeline.expire(key, PREVIEW_TTL)
        pipeline.execute()


def get_preview_scores(preview_id: str) -> dict[str, float | None]:
    scores = redis_clusters.get("default").hgetall(_scores_key(preview_id))
    return {entity_id: json.loads(score) for entity_id, score in scores.items()}


def _key(preview_id: str) -> str:
    return f"telemetry-classifiers:preview:{preview_id}"


def _scores_key(preview_id: str) -> str:
    return f"{_key(preview_id)}:scores"
