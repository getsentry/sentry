from __future__ import annotations

import logging
import math
import time
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import sentry_sdk
from django.conf import settings
from django.db.models import Max, Min
from taskbroker_client.task import Task
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry import options
from sentry.hybridcloud.models.outbox import (
    CellOutboxBase,
    ControlOutboxBase,
    OutboxBase,
    OutboxFlushError,
)
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.hybridcloud.tasks.backfill_outboxes import backfill_outboxes_for
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import hybridcloud_control_tasks, hybridcloud_tasks
from sentry.utils import metrics
from sentry.utils.env import in_test_environment

logger = logging.getLogger(__name__)


@instrumented_task(
    name="sentry.tasks.enqueue_outbox_jobs_control",
    namespace=hybridcloud_control_tasks,
    silo_mode=SiloMode.CONTROL,
    processing_deadline_duration=30,
)
def enqueue_outbox_jobs_control(
    concurrency: int | None = None, process_outbox_backfills: bool = True, **kwargs: Any
) -> None:
    schedule_batch(
        silo_mode=SiloMode.CONTROL,
        drain_task=drain_outbox_shards_control,
        concurrency=concurrency,
        process_outbox_backfills=process_outbox_backfills,
    )


@instrumented_task(
    name="sentry.tasks.enqueue_outbox_jobs",
    namespace=hybridcloud_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=30,
)
def enqueue_outbox_jobs(
    concurrency: int | None = None, process_outbox_backfills: bool = True, **kwargs: Any
) -> None:
    schedule_batch(
        silo_mode=SiloMode.CELL,
        drain_task=drain_outbox_shards,
        concurrency=concurrency,
        process_outbox_backfills=process_outbox_backfills,
    )


# The number of jobs created each turn of the scheduler to process batches of outboxes.
# Increasing this value reduces latency but reduces throughput as well, since it means less
# coalescing happening before processing. Tuning this down increases latency but also
# increases throughput thanks to greater levels of latency.  There is a logarithmic
# relationship between the id space of shard_identifiers and the amount of unique,
# non coalesced work.
CONCURRENCY = 5

# Leaves headroom for the last message to finish before the processing deadline.
DRAIN_PROCESSING_DEADLINE = 90
DRAIN_STOP_STARTING_AFTER = timedelta(seconds=60)


def schedule_batch(
    silo_mode: SiloMode,
    drain_task: Task[Any, Any],
    concurrency: int | None = None,
    process_outbox_backfills: bool = True,
) -> None:
    scheduled_count = 0

    try:
        for outbox_name in settings.SENTRY_HYBRIDCLOUD_OUTBOX_MODELS[silo_mode.name]:
            outbox_model: type[OutboxBase] = OutboxBase.from_outbox_name(outbox_name)
            scheduled_count += schedule_outbox_model(
                silo_mode=silo_mode,
                outbox_model=outbox_model,
                drain_task=drain_task,
                concurrency=concurrency,
                drain_task_kwargs={"outbox_name": outbox_name},
            )
        if process_outbox_backfills:
            backfill_outboxes_for(silo_mode, scheduled_count)

    except Exception:
        sentry_sdk.capture_exception()
        raise


def _category_name(category: int) -> str:
    try:
        return OutboxCategory(category).name
    except ValueError:
        logger.warning("deliver_from_outbox.unknown_category", extra={"category": category})
        return f"UNKNOWN_{category}"


def schedule_outbox_model(
    *,
    silo_mode: SiloMode,
    outbox_model: type[OutboxBase],
    drain_task: Task[Any, Any],
    concurrency: int | None = None,
    drain_task_kwargs: Mapping[str, Any] | None = None,
) -> int:
    if not concurrency:
        concurrency = CONCURRENCY

    id_range = outbox_model.objects.all().aggregate(Min("id"), Max("id"))
    identifier_low = id_range["id__min"] or 0
    identifier_high = id_range["id__max"] or -1
    if identifier_high < identifier_low:
        return 0

    scheduled_count = identifier_high - identifier_low + 1
    batch_size = math.ceil(scheduled_count / concurrency)
    metrics_tags = dict(silo_mode=silo_mode.name, outbox_name=outbox_model._meta.label)
    metrics.gauge(
        "deliver_from_outbox.queued_batch_size",
        value=batch_size,
        tags=metrics_tags,
        sample_rate=1.0,
    )

    # Notably, when low and high are close, some tasks process future ids. That's fine.
    task_kwargs = drain_task_kwargs or {}
    for i in range(concurrency):
        drain_task.delay(
            outbox_identifier_low=identifier_low + i * batch_size,
            outbox_identifier_hi=identifier_low + (i + 1) * batch_size,
            **task_kwargs,
        )

    deepest_shards = outbox_model.get_shard_depths_descending(limit=5)
    max_shard_depth = float(deepest_shards[0]["depth"]) if deepest_shards else 0.0
    metrics.gauge(
        "deliver_from_outbox.maximum_shard_depth",
        value=max_shard_depth,
        tags=metrics_tags,
        sample_rate=1.0,
    )

    if options.get("hybridcloud.outbox.deep_shard_logging.enabled"):
        _log_deep_shards(outbox_model, deepest_shards, metrics_tags)

    # The per-category depths cover every row, so their sum is the total count
    # and saves a second full scan of the table.
    if options.get("hybridcloud.outbox.category_depth_metric.enabled"):
        category_depths = _get_category_depths(outbox_model)
        _record_category_depths(silo_mode, outbox_model, category_depths)
        outbox_count = sum(category_depths.values())
    else:
        outbox_count = outbox_model.get_total_outbox_count()

    metrics.gauge(
        "deliver_from_outbox.total_outbox_count",
        value=outbox_count,
        tags=metrics_tags,
        sample_rate=1.0,
    )
    return scheduled_count


def _log_deep_shards(
    outbox_model: type[OutboxBase],
    deepest_shards: list[dict[str, int | str]],
    metrics_tags: Mapping[str, str],
) -> None:
    # The maximum_shard_depth metric alone doesn't identify which shard is
    # backed up, so log the sharding columns of any shard over the threshold.
    threshold = options.get("hybridcloud.outbox.deep_shard_logging.threshold")
    for shard in deepest_shards:
        if int(shard["depth"]) < threshold:
            break
        shard_key = {column: shard[column] for column in outbox_model.sharding_columns}
        category_breakdown = outbox_model.get_shard_category_breakdown(shard_key)
        top_category = category_breakdown[0]["category"] if category_breakdown else None
        logger.warning(
            "deliver_from_outbox.deep_shard",
            extra={
                **metrics_tags,
                **shard,
                "category": (_category_name(top_category) if top_category is not None else None),
            },
        )


def _get_category_depths(outbox_model: type[OutboxBase]) -> dict[tuple[str | None, int], int]:
    # Only control outboxes are addressed to a cell.
    if issubclass(outbox_model, ControlOutboxBase):
        return {key: depth for key, depth in outbox_model.get_cell_category_depths().items()}
    return {
        (None, category): depth for category, depth in outbox_model.get_category_depths().items()
    }


def _record_category_depths(
    silo_mode: SiloMode,
    outbox_model: type[OutboxBase],
    category_depths: Mapping[tuple[str | None, int], int],
) -> None:
    for (cell_name, category), depth in category_depths.items():
        tags = {
            "silo": silo_mode.value.lower(),
            "type": outbox_model.__name__,
            "category": _category_name(category),
        }
        if cell_name is not None:
            tags["destination_cell"] = cell_name
        metrics.gauge(
            "deliver_from_outbox.category_shard_depth",
            value=depth,
            tags=tags,
            sample_rate=1.0,
        )


@instrumented_task(
    name="sentry.tasks.drain_outbox_shards",
    namespace=hybridcloud_tasks,
    processing_deadline_duration=DRAIN_PROCESSING_DEADLINE,
    silo_mode=SiloMode.CELL,
)
def drain_outbox_shards(
    outbox_identifier_low: int = 0,
    outbox_identifier_hi: int = 0,
    outbox_name: str | None = None,
) -> None:
    try:
        if outbox_name is None:
            outbox_name = settings.SENTRY_HYBRIDCLOUD_OUTBOX_MODELS["CELL"][0]

        assert outbox_name, "Could not determine outbox name"
        outbox_model: type[CellOutboxBase] = CellOutboxBase.from_outbox_name(outbox_name)

        process_outbox_batch(
            outbox_identifier_hi,
            outbox_identifier_low,
            outbox_model,
            stop_starting_after=DRAIN_STOP_STARTING_AFTER,
        )
    except Exception:
        sentry_sdk.capture_exception()
        raise


@instrumented_task(
    name="sentry.tasks.drain_outbox_shards_control",
    namespace=hybridcloud_control_tasks,
    processing_deadline_duration=DRAIN_PROCESSING_DEADLINE,
    silo_mode=SiloMode.CONTROL,
)
def drain_outbox_shards_control(
    outbox_identifier_low: int = 0,
    outbox_identifier_hi: int = 0,
    outbox_name: str | None = None,
) -> None:
    try:
        if outbox_name is None:
            outbox_name = settings.SENTRY_HYBRIDCLOUD_OUTBOX_MODELS["CONTROL"][0]

        assert outbox_name, "Could not determine outbox name"
        outbox_model: type[ControlOutboxBase] = ControlOutboxBase.from_outbox_name(outbox_name)

        process_outbox_batch(
            outbox_identifier_hi,
            outbox_identifier_low,
            outbox_model,
            stop_starting_after=DRAIN_STOP_STARTING_AFTER,
        )
    except Exception:
        sentry_sdk.capture_exception()
        raise


def _caused_by_processing_deadline(exc: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, ProcessingDeadlineExceeded):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


def process_outbox_batch(
    outbox_identifier_hi: int,
    outbox_identifier_low: int,
    outbox_model: type[OutboxBase],
    *,
    stop_starting_after: timedelta | None = None,
) -> int:
    # stop_starting_after limits when new messages start, not total runtime: the message in
    # progress runs to completion, so leave headroom for it. Unstarted work is left for a later batch.
    stop_starting_at = (
        time.monotonic() + stop_starting_after.total_seconds()
        if stop_starting_after is not None
        else None
    )
    processed_count: int = 0
    for shard_attributes in outbox_model.find_scheduled_shards(
        outbox_identifier_low, outbox_identifier_hi
    ):
        if stop_starting_at is not None and time.monotonic() >= stop_starting_at:
            metrics.incr(
                "deliver_from_outbox.batch_stopped_early",
                tags={"outbox_name": outbox_model._meta.label},
                sample_rate=1.0,
            )
            break

        shard_outbox: OutboxBase | None = outbox_model.prepare_next_from_shard(shard_attributes)
        if not shard_outbox:
            continue

        try:
            processed_count += 1
            shard_outbox.drain_shard(flush_all=True, stop_starting_at=stop_starting_at)
        except Exception as e:
            # A deadline that fires mid-transaction can leave the connection inside an open
            # transaction while Django believes it is in autocommit. Continuing to drain on that
            # connection nests every later shard in one uncommitted transaction.
            if _caused_by_processing_deadline(e):
                raise
            with sentry_sdk.isolation_scope() as scope:
                if isinstance(e, OutboxFlushError):
                    scope.set_tag("outbox.category", e.outbox.category)
                    scope.set_tag("outbox.shard_scope", e.outbox.shard_scope)
                    scope.set_context(
                        "outbox",
                        {
                            "shard_identifier": e.outbox.shard_identifier,
                            "object_identifier": e.outbox.object_identifier,
                        },
                    )
                sentry_sdk.capture_exception(e)
                # In production, it's ok to just continue processing forward, but in tests we aim to surface
                # problems aggressively.
                if in_test_environment():
                    raise
    return processed_count
