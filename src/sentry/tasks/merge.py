import logging
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from typing import Any

import sentry_sdk
from django.db import DataError, IntegrityError, router, transaction
from django.db.models import F, Q, QuerySet
from django.db.models.functions import Coalesce, Greatest, Least
from psycopg2.errors import UniqueViolation
from taskbroker_client.retry import Retry
from taskbroker_client.state import current_task

from sentry import eventstream, similarity
from sentry.db.models.base import Model
from sentry.inbox.issue_merge import merge_issue_inbox_items
from sentry.issues.derived.processing import invalidate_group_derived_data
from sentry.issues.merge_tracking import (
    operation_kwargs,
    record_local_move_completion,
    record_merge_sample_events,
    record_progress,
)
from sentry.issues.models.groupactionlogentry import GroupActionLogEntry
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    OperationFailureReason,
    OperationStatus,
)
from sentry.killswitches import killswitch_matches_context
from sentry.models.group import Group
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.grouprelease import GroupRelease
from sentry.models.release import get_group_release_cache_key
from sentry.seer.similarity.utils import project_uses_seer_similarity
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task, track_group_async_operation
from sentry.tasks.post_process import fetch_buffered_group_stats
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.taskworker.selfchain_idempotency import already_spawned, mark_spawned
from sentry.utils import metrics
from sentry.utils.cache import cache
from sentry.workflow_engine.handlers.condition.utils.releases import clear_first_last_release_cache

logger = logging.getLogger("sentry.merge")
delete_logger = logging.getLogger("sentry.deletions.async")

# Identifies this task in the self-chain idempotency guard.
_TASK_KEY = "merge_groups"


_START_TASK_KEY = "start_merge_groups"


@instrumented_task(
    name="sentry.tasks.merge.start_merge_groups",
    namespace=issues_merge_tasks,
    retry=Retry(delay=60 * 5),
    silo_mode=SiloMode.CELL,
)
def start_merge_groups(
    from_object_ids: list[int] | None = None,
    to_object_id: int | str | None = None,
    transaction_id: str | None = None,
    eventstream_state: Mapping[str, Any] | None = None,
    operation_id: int | None = None,
) -> bool:
    if not (from_object_ids and to_object_id):
        logger.error("merge.start.missing_params", extra={"transaction_id": transaction_id})
        return False

    task_state = current_task()
    activation_id = task_state.id if task_state else None
    if activation_id and already_spawned(_START_TASK_KEY, activation_id):
        logger.info(
            "merge.start.duplicate_redelivery.skipped",
            extra={"transaction_id": transaction_id, "activation_id": activation_id},
        )
        metrics.incr("taskworker.selfchain.duplicate_skipped", tags={"task": _START_TASK_KEY})
        return True

    logger.info(
        "merge.start",
        extra={
            "transaction_id": transaction_id,
            "to_group_id": to_object_id,
            "from_group_ids": from_object_ids,
            "num_groups": len(from_object_ids),
        },
    )
    metrics.incr("merge.started")

    if operation_id is not None and eventstream_state:
        record_merge_sample_events(operation_id)

    merge_groups.delay(
        from_object_ids=from_object_ids,
        to_object_id=to_object_id,
        transaction_id=transaction_id,
        eventstream_state=eventstream_state,
        **operation_kwargs(operation_id),
    )
    if activation_id:
        mark_spawned(_START_TASK_KEY, activation_id)
    return True


@instrumented_task(
    name="sentry.tasks.merge.merge_groups",
    namespace=issues_merge_tasks,
    retry=Retry(delay=60 * 5),
    processing_deadline_duration=300,
    silo_mode=SiloMode.CELL,
)
@track_group_async_operation
def merge_groups(
    from_object_ids: list[int] | None = None,
    to_object_id: int | str | None = None,
    transaction_id: str | None = None,
    eventstream_state: Mapping[str, Any] | None = None,
    recursed: bool = False,  # Deprecated: tolerated for in-flight tasks during rolling deploy
    operation_id: int | None = None,
) -> bool:
    from sentry.models.group import get_group_with_redirect
    from sentry.models.groupredirect import GroupRedirect

    if not (from_object_ids and to_object_id):
        logger.error("group.malformed.missing_params", extra={"transaction_id": transaction_id})
        return False

    # Self-chain idempotency guard. If this activation already produced its continuation in a
    # prior delivery, this execution is a broker re-pend: no-op so we don't fork the chain (and
    # skip the redundant re-processing). Only effective inside a worker (current_task() set).
    task_state = current_task()
    activation_id = task_state.id if task_state else None
    if activation_id and already_spawned(_TASK_KEY, activation_id):
        logger.info(
            "merge.duplicate_redelivery.skipped",
            extra={"transaction_id": transaction_id, "activation_id": activation_id},
        )
        metrics.incr("taskworker.selfchain.duplicate_skipped", tags={"task": _TASK_KEY})
        return True

    # Operate on one "from" group per task iteration. The task is recursed
    # until each group has been merged.
    from_object_id = from_object_ids[0]

    logger.info(
        "merge.batch",
        extra={
            "transaction_id": transaction_id,
            "from_object_id": from_object_id,
            "remaining_groups": len(from_object_ids),
            "to_group_id": to_object_id,
        },
    )

    try:
        new_group, _ = get_group_with_redirect(
            to_object_id,
            queryset=Group.objects.select_related("project__organization"),
        )
    except Group.DoesNotExist:
        logger.warning(
            "group.malformed.invalid_id",
            extra={"transaction_id": transaction_id, "old_object_ids": from_object_ids},
        )
        if operation_id is not None:
            project_id = IssueMergeOperation.objects.values_list(
                "project_id", flat=True
            ).get_or_none(id=operation_id)
            # Every operation has a project, so None means there is no matching operation.
            if project_id is not None:
                record_progress(
                    IssueMergeOperation,
                    project_id,
                    operation_id,
                    status=OperationStatus.NEEDS_ATTENTION,
                    failure_reason=OperationFailureReason.DESTINATION_MISSING,
                )
        return False

    if killswitch_matches_context(
        "merge.killswitch-projects", {"project_id": new_group.project_id}
    ):
        logger.warning(
            "merge.halted_by_killswitch",
            extra={"transaction_id": transaction_id, "new_group_id": new_group.id},
        )
        cutoff = eventstream.backend.end_merge(eventstream_state) if eventstream_state else None
        record_progress(
            IssueMergeOperation,
            new_group.project_id,
            operation_id,
            status=OperationStatus.NEEDS_ATTENTION,
            failure_reason=OperationFailureReason.LEGACY_KILLSWITCH,
            historical_cutoff=cutoff,
        )
        return False

    record_progress(IssueMergeOperation, new_group.project_id, operation_id)
    try:
        group = Group.objects.select_related("project").get(id=from_object_id)
    except Group.DoesNotExist:
        from_object_ids.remove(from_object_id)

        logger.warning(
            "group.malformed.invalid_id",
            extra={"transaction_id": transaction_id, "old_object_id": from_object_id},
        )
    else:
        batch = next_merge_object_batch(group, new_group)
        if batch:
            batch.move(new_group, transaction_id)
            record_progress(
                IssueMergeOperation,
                group.project_id,
                operation_id,
                batch_cursor={"source_id": group.id, **batch.position},
            )

        else:
            # There are no more objects to merge for *this* "from" group, remove it
            # from the list of "from" groups that are being merged, and finish the
            # work for this group.
            from_object_ids.remove(from_object_id)

            # Don't do MinHash work if we use embeddings-based similarity.
            if not project_uses_seer_similarity(group.project):
                similarity.merge(group.project, new_group, [group], allow_unsafe=True)

            # Fetch buffered stats before deleting the group
            fetch_buffered_group_stats(group)

            previous_group_id = group.id
            with transaction.atomic(router.db_for_write(GroupRedirect)):
                # Personal inbox recipients are scoped to the original issue's project.
                if group.project_id == new_group.project_id:
                    merge_issue_inbox_items(group, new_group)
                GroupRedirect.create_for_group(group, new_group)
                group.delete()
            delete_logger.info(
                "object.delete.executed",
                extra={
                    "object_id": previous_group_id,
                    "transaction_id": transaction_id,
                    "model": Group.__name__,
                },
            )

            new_group.update(
                # TODO(dcramer): ideally these would be SQL clauses
                first_seen=min(group.first_seen, new_group.first_seen),
                last_seen=max(group.last_seen, new_group.last_seen),
            )
            try:
                # it's possible to hit an out of range value for counters
                new_group.update(
                    times_seen=F("times_seen") + group.times_seen_with_pending,
                    num_comments=F("num_comments") + group.num_comments,
                )
            except DataError as e:
                with sentry_sdk.new_scope() as scope:
                    scope.set_extra("new_group_id", new_group.id)
                    scope.set_extra("old_group_id", group.id)
                    sentry_sdk.capture_exception(e, level="warning")
            record_progress(
                IssueMergeOperation,
                new_group.project_id,
                operation_id,
                batch_cursor={"completed_source_id": previous_group_id},
            )

    if from_object_ids:
        # This task is recursed until `from_object_ids` is empty and all
        # "from" groups have merged into the `to_group_id`.
        merge_groups.delay(
            from_object_ids=from_object_ids,
            to_object_id=to_object_id,
            transaction_id=transaction_id,
            eventstream_state=eventstream_state,
            **operation_kwargs(operation_id),
        )
        # Record that this activation has spawned its continuation. A subsequent re-pend of this
        # same activation will short-circuit at the guard above instead of spawning again.
        if activation_id:
            mark_spawned(_TASK_KEY, activation_id)
    else:
        invalidate_group_derived_data(new_group.id)

        cutoff = None
        if eventstream_state:
            # All `from_object_ids` have been merged!
            cutoff = eventstream.backend.end_merge(eventstream_state)
        record_local_move_completion(
            IssueMergeOperation, new_group.project_id, operation_id, cutoff
        )

    return True


def combine_release_history(obj: GroupRelease | GroupEnvironment, destination: Group) -> bool:
    """Return False if the destination has no matching row and the source must be kept."""
    if isinstance(obj, GroupRelease):
        return (
            GroupRelease.objects.filter(
                project_id=destination.project_id,
                group_id=destination.id,
                release_id=obj.release_id,
                environment=obj.environment,
            ).update(
                first_seen=Least("first_seen", obj.first_seen),
                last_seen=Greatest("last_seen", obj.last_seen),
            )
            == 1
        )

    existing = GroupEnvironment.objects.filter(
        group_id=destination.id, environment_id=obj.environment_id
    )
    if obj.first_seen is not None:
        # Ingestion sets first_release only when the issue first appears in
        # this environment. Keep it paired with first_seen, even when null.
        updated = existing.filter(
            Q(first_seen__isnull=True) | Q(first_seen__gt=obj.first_seen)
        ).update(first_seen=obj.first_seen, first_release_id=obj.first_release_id)
        if updated:
            return True
    return existing.exists()


@dataclass
class MergeObjectBatch:
    queryset: QuerySet[Model]
    objects: list[Model]
    updates: dict[str, Any]
    source_group_id: int

    @property
    def position(self) -> dict[str, Any]:
        return {"model": self.queryset.model._meta.label, "last_object_id": self.objects[-1].id}

    def move(self, destination: Group, transaction_id: str | None) -> None:
        model = self.queryset.model
        for obj in self.objects:
            try:
                with transaction.atomic(using=router.db_for_write(model)):
                    self.queryset.filter(id=obj.id).update(**self.updates)
            except IntegrityError as error:
                if isinstance(obj, (GroupRelease, GroupEnvironment)):
                    if not isinstance(error.__cause__, UniqueViolation):
                        raise
                    if not combine_release_history(obj, destination):
                        raise
                else:
                    getattr(obj, "merge_counts", lambda _: None)(destination)
                obj_id = obj.id
                obj.delete()
                delete_logger.debug(
                    "object.delete.executed",
                    extra={
                        "object_id": obj_id,
                        "transaction_id": transaction_id,
                        "model": model.__name__,
                    },
                )

        # QuerySet.update bypasses the signals that normally clear release caches.
        if model in (GroupRelease, GroupEnvironment):
            transaction.on_commit(
                partial(self.clear_release_and_environment_caches, destination),
                using=router.db_for_write(model),
            )

    def clear_release_and_environment_caches(self, destination: Group) -> None:
        project_id = destination.project_id
        keys = []
        for group_id in (self.source_group_id, destination.id):
            if self.queryset.model is GroupRelease:
                clear_first_last_release_cache(group_id)
                keys.append(get_group_release_cache_key(project_id, group_id, first=True))
                keys.append(get_group_release_cache_key(project_id, group_id, first=False))

            for obj in self.objects:
                if isinstance(obj, GroupRelease):
                    keys.append(
                        GroupRelease.get_cache_key(group_id, obj.release_id, obj.environment)
                    )
                elif isinstance(obj, GroupEnvironment):
                    keys.append(GroupEnvironment.get_cache_key(group_id, obj.environment_id))
        cache.delete_many(keys)


def next_merge_object_batch(
    group: Group, new_group: Group, limit: int = 1000
) -> MergeObjectBatch | None:
    from sentry.models.activity import Activity
    from sentry.models.eventattachment import EventAttachment
    from sentry.models.groupassignee import GroupAssignee
    from sentry.models.grouphash import GroupHash
    from sentry.models.grouplink import GroupLink
    from sentry.models.groupmeta import GroupMeta
    from sentry.models.groupredirect import GroupRedirect
    from sentry.models.groupsubscription import GroupSubscription
    from sentry.models.userreport import UserReport

    models: tuple[type[Model], ...] = (
        Activity,
        GroupAssignee,
        # Until the hashes move, ingestion can recreate environment and release
        # rows on the source faster than the merge can move them.
        GroupHash,
        GroupEnvironment,
        GroupRelease,
        GroupLink,
        GroupSubscription,
        EventAttachment,
        UserReport,
        GroupRedirect,
        GroupMeta,
        GroupActionLogEntry,
    )
    for model in models:
        all_fields = [f.name for f in model._meta.get_fields()]

        # Not all models have a 'project' or 'project_id' field, but we make a best effort
        # to filter on one if it is available.
        # Also note that all_fields doesn't contain f.attname
        # (django ForeignKeys have only attribute "attname" where "_id" is implicitly appended)
        # but we still want to check for "project_id" because some models define a project_id bigint.
        has_project = "project_id" in all_fields or "project" in all_fields

        if has_project:
            project_qs = model.objects.filter(project_id=group.project_id)  # type: ignore[misc]
        else:
            project_qs = model.objects.all()

        update_kwargs: dict[str, Any] = {}
        if "group" in all_fields:
            queryset = project_qs.filter(group=group)  # type: ignore[misc]
            update_kwargs["group"] = new_group
        else:
            queryset = project_qs.filter(group_id=group.id)  # type: ignore[misc]
            update_kwargs["group_id"] = new_group.id

        if "original_group_id" in all_fields:
            # Only set original_group_id if not already set.
            update_kwargs["original_group_id"] = Coalesce(F("original_group_id"), group.id)

        # The resumable worker holds locks for the whole batch. Two sources
        # merging into the same issue can deadlock if they acquire locks on
        # the destination's unique keys in different orders.
        if model is GroupRelease:
            queryset = queryset.order_by("release_id", "environment")
        elif model is GroupEnvironment:
            queryset = queryset.order_by("environment_id")

        objects = list(queryset[:limit])
        if objects:
            return MergeObjectBatch(queryset, objects, update_kwargs, source_group_id=group.id)
    return None
