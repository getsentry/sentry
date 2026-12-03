from __future__ import annotations

from collections.abc import Mapping

from django.db.models import Max

from sentry import options
from sentry.debug_files.artifact_bundle_objectstore_migration.tasks import enqueue_shard
from sentry.models.artifactbundle import ArtifactBundle


def start_migration(*, num_shards: int, cursors: Mapping[int, int] | None = None) -> None:
    """Start the migration of artifact bundles to Objectstore.

    Progress lives only in task kwargs: each shard activation carries an
    inclusive ``cursor`` (the next id to start from) and enqueues its successor
    with that cursor moved downward past the batch just processed.

    Migrated bundles are no longer selected, so a shard that stopped can be
    resumed from the cursor of its last log, or restarted from the top.

    Args:
        num_shards: Number of partitions (``id % num_shards``).
        cursors: Optional map of ``shard_id -> cursor``. When omitted, every
            shard is enqueued at the current max id.
            When set, only the listed shards are enqueued (resume).
    """
    if not options.get("artifact-bundles.objectstore-migration.enabled"):
        raise RuntimeError("Artifact bundle Objectstore migration is killswitched")
    if num_shards < 1:
        raise ValueError("num_shards must be positive")

    if cursors is None:
        start_cursor = ArtifactBundle.objects.aggregate(max_id=Max("id"))["max_id"] or 0
        targets: Mapping[int, int] = {shard_id: start_cursor for shard_id in range(num_shards)}
    else:
        targets = cursors

    if any(shard_id < 0 or shard_id >= num_shards for shard_id in targets):
        raise ValueError("shard keys must be between 0 and num_shards - 1")

    for shard_id, cursor in targets.items():
        enqueue_shard(shard_id=shard_id, num_shards=num_shards, cursor=cursor)
