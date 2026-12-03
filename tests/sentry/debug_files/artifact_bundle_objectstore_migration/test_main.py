from __future__ import annotations

from unittest.mock import patch

import pytest

from sentry.debug_files.artifact_bundle_objectstore_migration import start_migration
from sentry.debug_files.artifact_bundle_objectstore_migration.tasks import migrate_shard
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options


class ArtifactBundleObjectstoreMigrationMainTest(TestCase):
    def test_start_migration_enqueues_shards(self) -> None:
        self.create_artifact_bundle(use_objectstore=False)
        start_cursor = self.create_artifact_bundle(use_objectstore=False).id

        with patch.object(migrate_shard, "apply_async_with_future") as enqueue:
            start_migration(num_shards=3)
            start_migration(num_shards=4, cursors={1: 40, 3: 41})

        # fresh run: every shard starts at the inclusive max id
        assert [c.kwargs["kwargs"] for c in enqueue.call_args_list[:3]] == [
            {"shard_id": shard_id, "num_shards": 3, "cursor": start_cursor} for shard_id in range(3)
        ]
        # resume: only the listed shards, with the given cursors
        assert [c.kwargs["kwargs"] for c in enqueue.call_args_list[3:]] == [
            {"shard_id": 1, "num_shards": 4, "cursor": 40},
            {"shard_id": 3, "num_shards": 4, "cursor": 41},
        ]
        # the delivery of every shard is awaited
        assert enqueue.return_value.result.call_count == 5

    def test_start_migration_rejects_invalid_input(self) -> None:
        with patch.object(migrate_shard, "apply_async_with_future") as enqueue:
            with pytest.raises(ValueError):
                start_migration(num_shards=0)
            with pytest.raises(ValueError):
                start_migration(num_shards=2, cursors={2: 10})
            with (
                override_options({"artifact-bundles.objectstore-migration.enabled": False}),
                pytest.raises(RuntimeError),
            ):
                start_migration(num_shards=2)

        enqueue.assert_not_called()
