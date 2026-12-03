from __future__ import annotations

import logging
import random
from time import monotonic

from django.db.models import F, Func, Value
from django.db.models.fields import IntegerField
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry import options
from sentry.debug_files.artifact_bundle_objectstore_migration.utils import migrate_artifact_bundle
from sentry.locks import locks
from sentry.models.artifactbundle import ArtifactBundle
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import debug_files_migration_tasks
from sentry.taskworker.selfchain_idempotency import already_spawned, mark_spawned
from sentry.utils import metrics
from sentry.utils.retries import ConditionalRetryPolicy, exponential_delay

logger = logging.getLogger(__name__)

_SHARD_TASK_KEY = "artifact_bundles_objectstore_migration_shard"
_BUNDLES_PER_ACTIVATION = 30
_ID_WINDOW_SIZE = 1_000_000
_PROCESSING_DEADLINE_SECONDS = 10 * 60
_SHARD_LOCK_DURATION_SECONDS = _PROCESSING_DEADLINE_SECONDS
_RETRY_DELAY_SECONDS = 60
# An activation that dies holding the shard lock leaves it locked for the lock's duration.
# Retries have to outlast that, and they also ride out longer outages of our dependencies.
_RETRY_TIMES = 60


def _is_enabled() -> bool:
    return bool(options.get("artifact-bundles.objectstore-migration.enabled"))


def enqueue_shard(*, shard_id: int, num_shards: int, cursor: int) -> None:
    """Enqueue one shard activation, and wait for Kafka to confirm its delivery.

    Raises if the delivery can't be confirmed, so that callers never record a successor that
    might not exist.
    """

    def enqueue() -> None:
        delivery = migrate_shard.apply_async_with_future(
            kwargs={
                "shard_id": shard_id,
                "num_shards": num_shards,
                "cursor": cursor,
            },
            headers={"sentry-propagate-traces": False},
        )
        # There is no delivery to wait for when tasks run eagerly.
        if delivery is not None:
            delivery.result()

    base_delay = exponential_delay(2)
    policy = ConditionalRetryPolicy(
        test_function=lambda attempt_number, _: attempt_number <= 2,
        delay_function=lambda n: random.uniform(base_delay(n), base_delay(n) * 2),
    )
    policy(enqueue)


@instrumented_task(
    name="sentry.debug_files.artifact_bundle_objectstore_migration.migrate_shard",
    namespace=debug_files_migration_tasks,
    # `ProcessingDeadlineExceeded` isn't an `Exception`, so it has to be listed for it to be retried.
    retry=Retry(
        times=_RETRY_TIMES,
        delay=_RETRY_DELAY_SECONDS,
        on=(Exception, ProcessingDeadlineExceeded),
    ),
    processing_deadline_duration=_PROCESSING_DEADLINE_SECONDS,
    silo_mode=SiloMode.CELL,
)
def migrate_shard(shard_id: int, num_shards: int, cursor: int, **kwargs: object) -> None:
    """Process one page of artifact bundles for a shard, then self-chain if more remain.

    Walks ids high → low.
    ``cursor`` is the inclusive first id to process on this activation.

    Any failure is raised for Taskbroker to retry the activation. Migrated bundles are no longer
    selected, so a retry continues from where the failed attempt stopped.

    Args:
        shard_id: Partition index in ``0..num_shards-1``.
        num_shards: Number of partitions; a bundle with ID ``id`` is assigned to
            shard ``id % num_shards``.
        cursor: Inclusive upper bound on ``ArtifactBundle.id``.
    """
    shard_started_at = monotonic()
    task = current_task()
    activation_id = task.id if task else None
    activation_attempt = task.attempt if task else None

    def log_extra(**extra: float | int | None) -> dict[str, float | int | None]:
        return {
            "shard_id": shard_id,
            "num_shards": num_shards,
            "cursor": cursor,
            "activation_attempt": activation_attempt,
            **extra,
        }

    if not _is_enabled():
        logger.info("artifact_bundles.objectstore_migration.killswitched", extra=log_extra())
        return

    if activation_id and already_spawned(_SHARD_TASK_KEY, activation_id):
        metrics.incr(
            "taskworker.selfchain.duplicate_skipped",
            tags={"task": _SHARD_TASK_KEY},
        )
        return

    bundle: ArtifactBundle | None = None
    lock = locks.get(
        key=f"artifact-bundles-objectstore-migration:{num_shards}:{shard_id}",
        duration=_SHARD_LOCK_DURATION_SECONDS,
        name="artifact_bundles_objectstore_migration_shard",
    )
    try:
        # Not acquiring the lock is a failure like any other: this activation still has work to do
        # once the activation that holds the lock is done, or once the lock expires.
        with lock.acquire():
            lower_bound = max(cursor - _ID_WINDOW_SIZE, 0)
            to_migrate = list(
                ArtifactBundle.objects.filter(
                    id__lte=cursor,
                    id__gt=lower_bound,
                    file_id__isnull=False,
                )
                .annotate(
                    _migration_shard=Func(
                        F("id"), Value(num_shards), function="MOD", output_field=IntegerField()
                    )
                )
                .filter(_migration_shard=shard_id)
                .select_related("file")
                .order_by("-id")[:_BUNDLES_PER_ACTIVATION]
            )
            for bundle in to_migrate:
                if not _is_enabled():
                    logger.info(
                        "artifact_bundles.objectstore_migration.killswitched",
                        extra=log_extra(next_artifact_bundle_id=bundle.id),
                    )
                    return
                migrate_artifact_bundle(bundle)
        bundle = None

        query_limit_reached = len(to_migrate) == _BUNDLES_PER_ACTIVATION
        lowest_id = to_migrate[-1].id if to_migrate else None
        next_cursor = to_migrate[-1].id - 1 if query_limit_reached else lower_bound
        logger.info(
            "artifact_bundles.objectstore_migration.shard_progress",
            extra=log_extra(
                processed_this_activation=len(to_migrate),
                lowest_id=lowest_id,
                next_cursor=next_cursor,
                duration_seconds=monotonic() - shard_started_at,
            ),
        )

        if next_cursor <= 0:
            logger.info(
                "artifact_bundles.objectstore_migration.shard_completed",
                extra=log_extra(lowest_id=lowest_id),
            )
            return

        # The lock is released by now. A successor enqueued while still holding it could start
        # before the release, and fail to acquire the lock.
        enqueue_shard(shard_id=shard_id, num_shards=num_shards, cursor=next_cursor)
    except BaseException:
        extra = log_extra(failed_artifact_bundle_id=bundle.id if bundle is not None else None)
        if task is not None and task.retries_remaining:
            logger.warning(
                "artifact_bundles.objectstore_migration.shard_retrying",
                extra=extra,
                exc_info=True,
            )
        else:
            # Nothing continues this shard from here. It has to be resumed from its cursor.
            logger.exception("artifact_bundles.objectstore_migration.shard_failed", extra=extra)
        raise

    # Only reached once Kafka confirmed the delivery of the successor.
    if activation_id:
        mark_spawned(_SHARD_TASK_KEY, activation_id)
    logger.info(
        "artifact_bundles.objectstore_migration.successor_enqueued",
        extra=log_extra(next_cursor=next_cursor),
    )
