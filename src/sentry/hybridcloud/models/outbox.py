from __future__ import annotations

import abc
import contextlib
import datetime
import logging
import threading
import time
from collections.abc import Generator, Iterable, Mapping
from typing import Any, Self

import psycopg2.errors
from django import db
from django.db import (
    DatabaseError,
    InterfaceError,
    OperationalError,
    connections,
    models,
    router,
    transaction,
)
from django.db.models import Count, Max, Min
from django.db.models.functions import Now
from django.db.transaction import Atomic
from django.utils import timezone
from sentry_sdk import traces
from sentry_sdk.traces import StreamedSpan
from taskbroker_client.state import current_task
from taskbroker_client.task import Task

from sentry import options
from sentry.app import env
from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    BoundedBigIntegerField,
    BoundedPositiveIntegerField,
    Model,
    cell_silo_model,
    control_silo_model,
    sane_repr,
)
from sentry.db.postgres.helpers import can_reconnect
from sentry.db.postgres.transactions import (
    django_test_transaction_water_mark,
    enforce_constraints,
    in_test_assert_no_transaction,
)
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.hybridcloud.outbox.signals import process_cell_outbox, process_control_outbox
from sentry.hybridcloud.rpc import CELL_NAME_LENGTH
from sentry.silo.base import SiloMode
from sentry.silo.safety import unguarded_write
from sentry.utils import metrics
from sentry.utils.env import in_test_environment

THE_PAST = datetime.datetime(2016, 8, 1, 0, 0, 0, 0, tzinfo=datetime.UTC)

logger = logging.getLogger(__name__)


class OutboxFlushError(Exception):
    def __init__(self, message: str, outbox: OutboxBase) -> None:
        super().__init__(message)
        self.outbox = outbox


class OutboxDatabaseError(DatabaseError):
    pass


class InvalidOutboxError(Exception):
    pass


def _ensure_not_null(k: str, v: Any) -> Any:
    if v is None:
        raise ValueError(f"Attribute {k} was None, but it needed to be set!")
    return v


def _current_caller() -> str:
    """The endpoint (method:url_name) or task running a synchronous drain."""
    request = env.request
    if request is not None and request.resolver_match is not None:
        return f"{request.method}:{request.resolver_match.url_name or 'unknown'}"
    task = current_task()
    if task is not None:
        return task.taskname
    return "unknown"


def _report_context_depth(depth: int) -> None:
    # Reporting must never block the write.
    try:
        min_depth = options.get("hybridcloud.outbox.context_depth_metric.min_depth")
        if min_depth <= 0 or depth < min_depth:
            return
        tags = {"depth": str(depth), "caller": _current_caller()}
        metrics.incr("outbox.context.depth", tags=tags, sample_rate=1.0)
    except Exception:
        logger.exception("outbox.context_depth_metric.failed")


class OutboxBase(Model):
    sharding_columns: Iterable[str]
    coalesced_columns: Iterable[str]

    def should_skip_shard(self) -> bool:
        if self.shard_scope == OutboxScope.ORGANIZATION_SCOPE:
            return self.shard_identifier in options.get(
                "hybrid_cloud.authentication.disabled_organization_shards"
            )
        if self.shard_scope == OutboxScope.USER_SCOPE:
            return self.shard_identifier in options.get(
                "hybrid_cloud.authentication.disabled_user_shards"
            )
        if self.shard_scope == OutboxScope.ORG_AUTH_TOKEN_SCOPE:
            # Sharded by token, so match the org from the payload to keep the org switch working.
            organization_id = (self.payload or {}).get("organization_id")
            return organization_id is not None and organization_id in options.get(
                "hybrid_cloud.authentication.disabled_organization_shards"
            )
        return False

    @classmethod
    def from_outbox_name(cls, name: str) -> type[Self]:
        from django.apps import apps

        app_name, model_name = name.split(".")
        outbox_model = apps.get_model(app_name, model_name)
        assert issubclass(outbox_model, cls)
        return outbox_model

    @classmethod
    def next_object_identifier(cls) -> int:
        using = router.db_for_write(cls)
        with connections[using].cursor() as cursor:
            cursor.execute("SELECT nextval(%s)", [f"{cls._meta.db_table}_id_seq"])
            return cursor.fetchone()[0]

    @classmethod
    def find_scheduled_shards(cls, low: int = 0, hi: int | None = None) -> list[Mapping[str, Any]]:
        q = cls.objects.values(*cls.sharding_columns).filter(
            scheduled_for__lte=timezone.now(), id__gte=low
        )
        if hi is not None:
            q = q.filter(id__lt=hi)

        return list(
            {k: row[k] for k in cls.sharding_columns}
            for row in q.annotate(
                scheduled_for=Min("scheduled_for"),
                max_id=Max("id"),
            ).order_by("scheduled_for", "max_id")
        )

    @classmethod
    def prepare_next_from_shard(cls, row: Mapping[str, Any]) -> Self | None:
        using = router.db_for_write(cls)
        try:
            with transaction.atomic(using=using, savepoint=False):
                next_outbox: OutboxBase | None
                next_outbox = (
                    cls(**row)
                    .selected_messages_in_shard()
                    .order_by("id")
                    .select_for_update(nowait=True)
                    .first()
                )
                if not next_outbox:
                    return None

                # We rely on 'proof of failure by remaining' to handle retries -- basically, by scheduling this shard, we
                # expect all objects to be drained before the next schedule comes around, or else we will run again.
                # Note that the system does not strongly protect against concurrent processing -- this is expected in the
                # case of drains, for instance.
                now = timezone.now()
                next_outbox.selected_messages_in_shard().update(
                    scheduled_for=next_outbox.next_schedule(now), scheduled_from=now
                )

                return next_outbox

        except OperationalError as e:
            # If concurrent locking is happening on the table, gracefully pass and allow
            # that work to process.
            if isinstance(e.__cause__, psycopg2.errors.LockNotAvailable):
                return None
            else:
                raise

    def _silo_and_type_tags(self) -> dict[str, str]:
        return {
            "silo": SiloMode.get_current_mode().value.lower(),
            "type": type(self).__name__,
        }

    def key_from(self, attrs: Iterable[str]) -> Mapping[str, Any]:
        return {k: _ensure_not_null(k, getattr(self, k)) for k in attrs}

    def selected_messages_in_shard(
        self, latest_shard_row: OutboxBase | None = None
    ) -> models.QuerySet[Self]:
        filters: Mapping[str, Any] = (
            {} if latest_shard_row is None else dict(id__lte=latest_shard_row.id)
        )
        return self.objects.filter(**self.key_from(self.sharding_columns), **filters)

    def select_coalesced_messages(self) -> models.QuerySet[Self]:
        return self.objects.filter(**self.key_from(self.coalesced_columns))

    class Meta:
        abstract = True

    __relocation_scope__ = RelocationScope.Excluded

    # Different shard_scope, shard_identifier pairings of messages are always deliverable in parallel
    shard_scope = BoundedPositiveIntegerField(choices=OutboxScope.as_choices(), null=False)
    shard_identifier = BoundedBigIntegerField(null=False)

    # Objects of equal scope, shard_identifier, category, and object_identifier are coalesced in processing.
    category = BoundedPositiveIntegerField(choices=OutboxCategory.as_choices(), null=False)
    object_identifier = BoundedBigIntegerField(null=False)

    # payload is used for outboxes that need to snapshot state like provisioning and audit logs.
    payload = models.JSONField(null=True)

    # The point at which this object was scheduled, used as a diff from scheduled_for to determine the intended delay.
    scheduled_from = models.DateTimeField(null=False, default=timezone.now)
    # The point at which this object is intended to be replicated, used for backoff purposes.  Keep in mind that
    # the largest back off effectively applies to the entire 'shard' key.
    scheduled_for = models.DateTimeField(null=False, default=THE_PAST)

    # Initial creation date for the outbox which should not be modified. Used for lag time calculation.
    date_added = models.DateTimeField(
        null=False, default=timezone.now, db_default=Now(), editable=False
    )

    def last_delay(self) -> datetime.timedelta:
        return max(self.scheduled_for - self.scheduled_from, datetime.timedelta(seconds=1))

    def next_schedule(self, now: datetime.datetime) -> datetime.datetime:
        return now + min((self.last_delay() * 2), datetime.timedelta(hours=1))

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not OutboxScope.scope_has_category(self.shard_scope, self.category):
            raise InvalidOutboxError(
                f"Outbox.category {self.category} ({OutboxCategory(self.category).name}) not configured for scope {self.shard_scope} ({OutboxScope(self.shard_scope).name})"
            )

        using = router.db_for_write(type(self))
        if _outbox_context.flushing_enabled:
            transaction.on_commit(self._drain_shard_with_metrics, using=using)
        elif _outbox_context.drain_soon:
            transaction.on_commit(self._enqueue_shard_drain, using=using)

        tags = {"category": OutboxCategory(self.category).name, **self._silo_and_type_tags()}
        metrics.incr("outbox.saved", 1, tags=tags, sample_rate=1.0)
        super().save(*args, **kwargs)

    def _enqueue_shard_drain(self) -> None:
        drain_task = self.get_shard_drain_task()

        # The row is committed, so the scheduled drain delivers it if this fails.
        try:
            # An id range holding only this row drains only its shard.
            drain_task.delay(
                outbox_identifier_low=self.id,
                outbox_identifier_hi=self.id + 1,
                outbox_name=self._meta.label,
            )
            tags = {"category": OutboxCategory(self.category).name, **self._silo_and_type_tags()}
            metrics.incr("outbox.shard_drain.enqueued", tags=tags, sample_rate=1.0)
        except Exception:
            logger.exception("outbox.enqueue_shard_drain.failed")

    def _drain_shard_with_metrics(self) -> None:
        category = OutboxCategory(self.category).name
        tags = {"category": category, "outbox_name": self._meta.label}
        # Tagging must never block the drain.
        try:
            if category in options.get("hybridcloud.outbox.sync_drain_caller_tag.categories"):
                tags["caller"] = _current_caller()
        except Exception:
            logger.exception("outbox.sync_drain_caller_tag.failed")
            tags["caller"] = "unknown"
        with metrics.timer("outbox.sync_shard_drain.duration", tags=tags, sample_rate=1.0):
            self.drain_shard()

    @contextlib.contextmanager
    def process_shard(self, latest_shard_row: OutboxBase | None) -> Generator[OutboxBase | None]:
        flush_all: bool = not bool(latest_shard_row)
        next_shard_row: OutboxBase | None
        using: str = db.router.db_for_write(type(self))
        with transaction.atomic(using=using), django_test_transaction_water_mark(using=using):
            try:
                next_shard_row = (
                    self.selected_messages_in_shard(latest_shard_row=latest_shard_row)
                    .select_for_update(nowait=flush_all)
                    .first()
                )
            except OperationalError as e:
                if isinstance(e.__cause__, psycopg2.errors.LockNotAvailable):
                    # If a non task flush process is running already, allow it to proceed without contention.
                    next_shard_row = None
                else:
                    raise

            yield next_shard_row

    @contextlib.contextmanager
    def process_coalesced(
        self,
        is_synchronous_flush: bool,
    ) -> Generator[OutboxBase | None]:
        coalesced: OutboxBase | None = self.select_coalesced_messages().last()
        first_coalesced: OutboxBase | None = self.select_coalesced_messages().first() or coalesced
        tags: dict[str, int | str] = {
            "category": "None",
            "synchronous": int(is_synchronous_flush),
            **self._silo_and_type_tags(),
        }

        if coalesced is not None:
            tags["category"] = OutboxCategory(self.category).name
            assert first_coalesced, "first_coalesced incorrectly set for non-empty coalesce group"
            metrics.timing(
                "outbox.coalesced_net_queue_time",
                datetime.datetime.now(tz=datetime.UTC).timestamp()
                - first_coalesced.date_added.timestamp(),
                tags=tags,
                sample_rate=1.0,
            )

        yield coalesced

        # If the context block didn't raise we mark messages as completed by deleting them.
        if coalesced is not None:
            assert first_coalesced, "first_coalesced incorrectly set for non-empty coalesce group"
            deleted_count = 0
            coalesced_older_count = 0

            # Use a fetch and delete loop as doing cleanup in a single query
            # causes timeouts with large datasets. Fetch in batches of 50 and
            # Apply the ID condition in python as filtering rows in postgres
            # leads to timeouts.
            #
            # When coalesced.id == first_coalesced.id the group has a single
            # row, so there are no older rows to batch-delete and we can skip
            # the probing SELECT entirely.
            while coalesced.id != first_coalesced.id:
                batch = self.select_coalesced_messages().values_list("id", flat=True)[:50]
                delete_ids = [item_id for item_id in batch if item_id < coalesced.id]
                if not len(delete_ids):
                    break
                self.objects.filter(id__in=delete_ids).delete()
                deleted_count += len(delete_ids)
                coalesced_older_count += len(delete_ids)

            # Only process the highest id after the others have been batch processed.
            # It's not guaranteed that the ordering of the batch processing is in order,
            # meaning that failures during deletion could leave an old, staler outbox
            # alive.
            coalesced_id = coalesced.id
            if not self.should_skip_shard():
                deleted_count += 1
                coalesced.delete()

            if coalesced_older_count > 0:
                self._maybe_log_unexpected_coalescing(
                    coalesced_id=coalesced_id, coalesced_count=coalesced_older_count
                )

            metrics.incr("outbox.processed", deleted_count, tags=tags, sample_rate=1.0)
            metrics.timing(
                "outbox.processing_lag",
                datetime.datetime.now(tz=datetime.UTC).timestamp()
                - first_coalesced.scheduled_from.timestamp(),
                tags=tags,
                sample_rate=1.0,
            )
            metrics.timing(
                "outbox.coalesced_net_processing_time",
                datetime.datetime.now(tz=datetime.UTC).timestamp()
                - first_coalesced.date_added.timestamp(),
                tags=tags,
                sample_rate=1.0,
            )

    def _maybe_log_unexpected_coalescing(self, coalesced_id: int, coalesced_count: int) -> None:
        """Log when older rows from a non-coalescing category were discarded.

        ``coalesced_count`` is the number of discarded older rows.
        """
        try:
            category = OutboxCategory(self.category)
        except ValueError:
            logger.warning(
                "outbox.unknown_category",
                extra={"category_value": self.category, "outbox_type": type(self).__name__},
            )
            return

        if not category.is_non_coalescing():
            return

        extra: dict[str, Any] = {
            "category": category.name,
            "category_value": int(category),
            "shard_scope": self.shard_scope,
            "shard_identifier": self.shard_identifier,
            "object_identifier": self.object_identifier,
            "coalesced_count": coalesced_count,
            "coalesced_id": coalesced_id,
            "outbox_type": type(self).__name__,
        }
        cell_name = getattr(self, "cell_name", None)
        if cell_name is not None:
            extra["cell_name"] = cell_name

        logger.error("outbox.unexpected_coalescing", extra=extra)

    def _set_span_data_for_coalesced_message(self, span: StreamedSpan, message: OutboxBase) -> None:
        tag_for_outbox = OutboxScope.get_tag_name(OutboxScope(message.shard_scope))
        span.set_attribute(tag_for_outbox, message.shard_identifier)
        span.set_attribute("outbox_id", message.id)
        span.set_attribute("outbox_shard_id", message.shard_identifier)
        span.set_attribute("outbox_category", OutboxCategory(message.category).name)
        span.set_attribute("outbox_scope", OutboxScope(message.shard_scope).name)

    def process(self, is_synchronous_flush: bool) -> bool:
        with self.process_coalesced(is_synchronous_flush=is_synchronous_flush) as coalesced:
            if coalesced is not None and not self.should_skip_shard():
                with (
                    metrics.timer(
                        "outbox.send_signal.duration",
                        tags={
                            "category": OutboxCategory(coalesced.category).name,
                            "synchronous": int(is_synchronous_flush),
                            **coalesced._silo_and_type_tags(),
                        },
                        sample_rate=1.0,
                    ),
                    traces.start_span(
                        name="outbox.process", attributes={"sentry.op": "outbox.process"}
                    ) as span,
                ):
                    self._set_span_data_for_coalesced_message(span=span, message=coalesced)
                    try:
                        coalesced.send_signal()
                    except Exception as e:
                        category_number = coalesced.category
                        category_name = OutboxCategory(category_number).name
                        error_message = (
                            f"Could not flush shard category={category_number} ({category_name})"
                        )

                        if in_test_environment():
                            orig_error = f"{type(e).__name__}: {e}"
                            error_message += (
                                "\n\nNOTE: This error is the last in a chain. If you are seeing "
                                + "this while running tests, your real problem is likely the error "
                                + "causing this flush error:"
                                + f"\n\n\t{orig_error}\n\n"
                                + "Scroll up to that error for details."
                            )

                        raise OutboxFlushError(error_message, coalesced) from e

                return True
        return False

    @abc.abstractmethod
    def send_signal(self) -> None:
        pass

    @abc.abstractmethod
    def get_shard_drain_task(self) -> Task[Any, Any]:
        pass

    def drain_shard(
        self,
        flush_all: bool = False,
        _test_processing_barrier: threading.Barrier | None = None,
        *,
        stop_starting_at: float | None = None,
    ) -> None:
        # stop_starting_at is a time.monotonic() value. Once it passes, no new message is started,
        # though at least one always is so the shard makes progress.
        in_test_assert_no_transaction(
            "drain_shard should only be called outside of any active transaction!"
        )

        try:
            stopped_early = False
            # When we are flushing in a local context, we don't care about outboxes created concurrently --
            # at best our logic depends on previously created outboxes.
            latest_shard_row: OutboxBase | None = None
            if not flush_all:
                latest_shard_row = self.selected_messages_in_shard().last()
                # If we're not flushing all possible shards, and we don't see any immediate values,
                # drop.
                if latest_shard_row is None:
                    return

            shard_row: OutboxBase | None
            # Only scopes whose handlers are idempotent belong here. Keyed on scope rather
            # than category because drain_shard processes every row in the shard.
            retry_on_disconnect = not flush_all and self.shard_scope in (
                OutboxScope.API_TOKEN_SCOPE,
                OutboxScope.PROVISION_SCOPE,
            )
            while True:
                try:
                    with self.process_shard(latest_shard_row) as shard_row:
                        if shard_row is None:
                            break

                        if _test_processing_barrier:
                            _test_processing_barrier.wait()

                        at_last_shard_row = (
                            shard_row.id == latest_shard_row.id if latest_shard_row else False
                        )

                        processed = shard_row.process(is_synchronous_flush=not flush_all)

                        if _test_processing_barrier:
                            _test_processing_barrier.wait()

                        # If we just processed the last designated row with no
                        # coalescing remaining, we're done. No need to check for more.
                        if not processed or at_last_shard_row:
                            break

                    if stop_starting_at is not None and time.monotonic() >= stop_starting_at:
                        stopped_early = True
                        break
                except (DatabaseError, InterfaceError) as e:
                    if not retry_on_disconnect or not can_reconnect(e):
                        raise

                    connection = connections[router.db_for_write(type(self))]
                    if connection.in_atomic_block:
                        raise

                    # The transaction containing the source operation and outbox creation
                    # has already committed. If the db connection dies during the outbox
                    # process(), retry the idempotent update once in a new transaction
                    # so we reacquire the shard lock.
                    retry_on_disconnect = False
                    connection.close()

            if stopped_early:
                # Claiming the shard backed off its schedule, as if this drain failed. Undo that so
                # the rows we didn't reach are picked up on the next run.
                now = timezone.now()
                self.selected_messages_in_shard().update(scheduled_for=now, scheduled_from=now)
                metrics.incr(
                    "outbox.drain_shard.stopped_early",
                    tags=self._silo_and_type_tags(),
                    sample_rate=1.0,
                )
        except (DatabaseError, InterfaceError) as e:
            raise OutboxDatabaseError(
                f"Failed to process Outbox, {OutboxCategory(self.category).name} due to database error",
            ) from e

    @classmethod
    def get_shard_depths_descending(cls, limit: int | None = 10) -> list[dict[str, int | str]]:
        """
        Queries all outbox shards for their total depth, aggregated by their
        sharding columns as specified by the outbox class implementation.

        :param limit: Limits the query to the top N rows with the greatest shard
        depth. If limit is None, the entire set of rows will be returned.
        :return: A list of dictionaries, containing shard depths and shard
        relevant column values.
        """
        if limit is not None:
            assert limit > 0, "Limit must be a positive integer if specified"

        base_depth_query = (
            cls.objects.values(*cls.sharding_columns).annotate(depth=Count("*")).order_by("-depth")
        )

        if limit is not None:
            base_depth_query = base_depth_query[0:limit]

        return list(base_depth_query)

    @classmethod
    def get_shard_category_breakdown(
        cls, shard_key: Mapping[str, int | str]
    ) -> list[dict[str, int]]:
        """
        For a single shard (identified by its sharding column values), returns
        depth broken down by category, ordered by depth descending. Intended
        for enriching logging about a shard already known to be deep -- a
        shard's sharding columns combined with category is too high
        cardinality for a metric tag.

        :param shard_key: A mapping of sharding column name to value, as
        returned by get_shard_depths_descending.
        :return: A list of dictionaries with "category" and "depth" keys,
        ordered by depth descending.
        """
        missing_columns = set(cls.sharding_columns) - shard_key.keys()
        assert not missing_columns, (
            f"shard_key must include all sharding columns to avoid an unbounded query, "
            f"missing: {missing_columns}"
        )
        rows = (
            cls.objects.filter(**shard_key)
            .values("category")
            .annotate(depth=Count("*"))
            .order_by("-depth")
        )
        return [{"category": row["category"], "depth": row["depth"]} for row in rows]

    @classmethod
    def get_category_depths(cls) -> dict[int, int]:
        """
        Queries all outbox shards for their total depth, summed across all
        shards and grouped only by category. Unlike get_shard_depths_descending,
        this collapses the shard dimension entirely, so it's suitable for
        SLO/backlog metrics where a shard-identifier tag would blow up
        cardinality.

        :return: A mapping of category value to total depth across all shards.
        """
        rows = cls.objects.values("category").annotate(depth=Count("*"))
        return {row["category"]: row["depth"] for row in rows}

    @classmethod
    def get_total_outbox_count(cls) -> int:
        return cls.objects.count()


# Outboxes bound from cell silo -> control silo
class CellOutboxBase(OutboxBase):
    def get_shard_drain_task(self) -> Task[Any, Any]:
        # Circular import: the task module imports these models.
        from sentry.hybridcloud.tasks.deliver_from_outbox import drain_outbox_shards

        return drain_outbox_shards

    def send_signal(self) -> None:
        process_cell_outbox.send(
            sender=OutboxCategory(self.category),
            payload=self.payload,
            object_identifier=self.object_identifier,
            shard_identifier=self.shard_identifier,
            shard_scope=self.shard_scope,
        )

    sharding_columns = ("shard_scope", "shard_identifier")
    coalesced_columns = ("shard_scope", "shard_identifier", "category", "object_identifier")

    class Meta:
        abstract = True

    __repr__ = sane_repr("payload", *coalesced_columns)


@cell_silo_model
class CellOutbox(CellOutboxBase):
    class Meta:
        app_label = "sentry"
        db_table = "sentry_regionoutbox"
        indexes = (
            models.Index(
                fields=(
                    "shard_scope",
                    "shard_identifier",
                    "category",
                    "object_identifier",
                )
            ),
            models.Index(
                fields=(
                    "shard_scope",
                    "shard_identifier",
                    "scheduled_for",
                )
            ),
            models.Index(fields=("shard_scope", "shard_identifier", "id")),
        )


# Outboxes bound from control silo -> cell silo
class ControlOutboxBase(OutboxBase):
    sharding_columns = ("cell_name", "shard_scope", "shard_identifier")
    coalesced_columns = (
        "cell_name",
        "shard_scope",
        "shard_identifier",
        "category",
        "object_identifier",
    )

    cell_name = models.CharField(max_length=CELL_NAME_LENGTH, db_column="region_name")

    @classmethod
    def get_cell_category_depths(cls) -> dict[tuple[str, int], int]:
        """
        Like get_category_depths, but also grouped by destination cell, so a
        backlog for one cell can be told apart from the rest.

        :return: A mapping of (cell name, category value) to total depth.
        """
        rows = cls.objects.values("cell_name", "category").annotate(depth=Count("*"))
        return {(row["cell_name"], row["category"]): row["depth"] for row in rows}

    def get_shard_drain_task(self) -> Task[Any, Any]:
        # Circular import: the task module imports these models.
        from sentry.hybridcloud.tasks.deliver_from_outbox import drain_outbox_shards_control

        return drain_outbox_shards_control

    def send_signal(self) -> None:
        process_control_outbox.send(
            sender=OutboxCategory(self.category),
            payload=self.payload,
            cell_name=self.cell_name,
            object_identifier=self.object_identifier,
            shard_identifier=self.shard_identifier,
            shard_scope=self.shard_scope,
            date_added=self.date_added,
            scheduled_for=self.scheduled_for,
        )

    class Meta:
        abstract = True

    __repr__ = sane_repr("payload", *coalesced_columns)


@control_silo_model
class ControlOutbox(ControlOutboxBase):
    class Meta:
        app_label = "sentry"
        db_table = "sentry_controloutbox"
        indexes = (
            models.Index(
                fields=(
                    "cell_name",
                    "shard_scope",
                    "shard_identifier",
                    "category",
                    "object_identifier",
                )
            ),
            models.Index(
                fields=(
                    "cell_name",
                    "shard_scope",
                    "shard_identifier",
                    "scheduled_for",
                )
            ),
            models.Index(fields=("cell_name", "shard_scope", "shard_identifier", "id")),
        )


def outbox_silo_modes() -> list[SiloMode]:
    cur = SiloMode.get_current_mode()
    result: list[SiloMode] = []
    if cur != SiloMode.CELL:
        result.append(SiloMode.CONTROL)
    if cur != SiloMode.CONTROL:
        result.append(SiloMode.CELL)
    return result


class OutboxContext(threading.local):
    depth: int = 0
    """The number of outbox_context blocks open on this thread."""
    flush_override: bool | None = None
    """The flush flag a caller passed to an enclosing outbox_context, or None if none did."""
    drain_soon: bool = False
    """Whether this or an enclosing outbox_context asked for a drain task on commit."""

    @property
    def flushing_enabled(self) -> bool | None:
        """Whether outbox saves drain on commit; None outside any outbox_context."""
        if self.depth == 0:
            return None

        # 1. A flag was passed to this context, or 2. to an enclosing one: use it
        if self.flush_override is not None:
            return self.flush_override

        # 3. No caller passed a flag: flush
        return True


_outbox_context = OutboxContext()


def get_outbox_flush_override() -> bool | None:
    """The flush flag a caller passed to an enclosing outbox_context, or None if none did."""
    return _outbox_context.flush_override


def outbox_flush_override_or(default: bool) -> bool:
    override = _outbox_context.flush_override
    return default if override is None else override


@contextlib.contextmanager
def outbox_context(
    inner: Atomic | None = None,
    flush: bool | None = None,
    check_constraints: bool = True,
    drain_soon: bool = False,
) -> Generator[Atomic | None]:
    """
    With *inner*, deferred constraints are checked when it exits so callers can catch
    IntegrityErrors from their own writes. This checks every deferred constraint pending in
    the whole transaction, not just those from writes in this block; pass
    ``check_constraints=False`` to leave them to the outer commit.

    With ``drain_soon=True``, each outbox saved here or in a nested context enqueues a
    task on commit that drains its shard, instead of waiting for the next scheduled drain.
    It has no effect on outboxes that flush, so pass ``flush=False`` unless the model
    already defaults to it.
    """
    assert inner or not drain_soon, "drain_soon requires a transaction"

    original_depth = _outbox_context.depth
    original_override = _outbox_context.flush_override
    original_drain_soon = _outbox_context.drain_soon
    depth = original_depth + 1

    # Without a flag of our own, keep the one an enclosing caller passed
    if flush is None:
        flush = original_override
    if original_drain_soon:
        drain_soon = True

    assert flush is False or inner, "Must either set a transaction or flush=False"

    if inner:
        assert inner.using is not None
        txn = enforce_constraints(inner) if check_constraints else inner
        with unguarded_write(using=inner.using), txn:
            _report_context_depth(depth)
            _outbox_context.depth = depth
            _outbox_context.flush_override = flush
            _outbox_context.drain_soon = drain_soon
            try:
                yield inner
            finally:
                _outbox_context.depth = original_depth
                _outbox_context.flush_override = original_override
                _outbox_context.drain_soon = original_drain_soon
    else:
        _report_context_depth(depth)
        _outbox_context.depth = depth
        _outbox_context.flush_override = flush
        _outbox_context.drain_soon = drain_soon
        try:
            yield None
        finally:
            _outbox_context.depth = original_depth
            _outbox_context.flush_override = original_override
            _outbox_context.drain_soon = original_drain_soon
