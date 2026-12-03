from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from enum import Enum, auto
from typing import Any, NamedTuple, Self
from uuid import UUID, uuid4

from django.contrib.postgres.fields import ArrayField
from django.db import models, router, transaction
from django.db.models import Q
from django.db.models.functions import Now

from sentry.backup.scopes import RelocationScope
from sentry.db.models import BoundedBigIntegerField, FlexibleForeignKey, cell_silo_model
from sentry.db.models.base import DefaultFieldsModel
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.models.grouphash import GroupHash


class OperationStatus(models.TextChoices):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETE = "complete"
    NEEDS_ATTENTION = "needs_attention"


class SnubaCompletion(Enum):
    """What we learned about the historical event move from one check."""

    PENDING = auto()
    CONFIRMED = auto()
    UNVERIFIABLE = auto()


class OperationStep(models.TextChoices):
    MOVE = "move"
    WAIT_FOR_SNUBA = "wait_for_snuba"
    REFRESH_SOURCE = "refresh_source"


REFRESH_READY_TO_CLAIM = Q(status=OperationStatus.RUNNING, step=OperationStep.REFRESH_SOURCE) & (
    Q(lease_expires_at__isnull=True) | Q(lease_expires_at__lte=Now())
)


UNFINISHED_STATUSES = (
    OperationStatus.QUEUED,
    OperationStatus.RUNNING,
    OperationStatus.NEEDS_ATTENTION,
)


class StaleOperationBatch(Exception):
    """Another worker owns the operation or the batch has already been applied."""


class BaseIssueOperation(DefaultFieldsModel):
    __relocation_scope__ = RelocationScope.Excluded

    project = FlexibleForeignKey("sentry.Project")
    actor_id = HybridCloudForeignKey("sentry.User", null=True, on_delete="SET_NULL")
    service_account_id = HybridCloudForeignKey(
        "service_accounts.ServiceAccount", null=True, on_delete="SET_NULL"
    )
    status = models.CharField(
        max_length=32, choices=OperationStatus, default=OperationStatus.QUEUED
    )
    step = models.CharField(max_length=32, choices=OperationStep, default=OperationStep.MOVE)
    worker_token = models.UUIDField(null=True)
    lease_expires_at = models.DateTimeField(null=True, db_index=True)
    retries_without_progress = models.PositiveIntegerField(default=0)
    historical_cutoff = models.DateTimeField(null=True)
    batch_cursor = models.JSONField(default=dict)

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=Q(actor_id__isnull=True) | Q(service_account_id__isnull=True),
                name="%(class)s_one_actor",
            ),
        ]

    def claim(
        self, *, lease_duration: timedelta, step: OperationStep = OperationStep.MOVE
    ) -> UUID | None:
        """Claim an available worker lease for the expected step."""
        token = uuid4()
        if step == OperationStep.MOVE:
            eligible = Q(status=OperationStatus.QUEUED) | Q(
                status=OperationStatus.RUNNING, lease_expires_at__lte=Now()
            )
        elif step == OperationStep.REFRESH_SOURCE:
            eligible = REFRESH_READY_TO_CLAIM
        else:
            return None
        claimed = (
            type(self)
            .objects.filter(eligible, id=self.id, step=step)
            .update(
                worker_token=token,
                status=OperationStatus.RUNNING,
                lease_expires_at=Now() + lease_duration,
                date_updated=Now(),
            )
        )
        return token if claimed else None

    def update_if_waiting_for_snuba(self, **fields: Any) -> bool:
        """Only the first poll to advance this row should act on the result."""
        return (
            type(self)
            .objects.filter(
                project_id=self.project_id,
                id=self.id,
                status=OperationStatus.RUNNING,
                step=OperationStep.WAIT_FOR_SNUBA,
            )
            .update(worker_token=None, lease_expires_at=None, date_updated=Now(), **fields)
            == 1
        )

    @contextmanager
    def apply_batch(
        self,
        *,
        worker_token: UUID,
        expected_cursor: dict[str, Any],
        next_cursor: dict[str, Any] | None = None,
        lease_duration: timedelta,
    ) -> Iterator[Self]:
        """Commit local writes and renew the claim together. Omit next_cursor when
        another field, such as destination_group_id or step, records the progress.
        """
        if expected_cursor == next_cursor:
            raise ValueError("A batch must advance the cursor")
        cls = type(self)
        with transaction.atomic(using=router.db_for_write(cls)):
            operation = cls.objects.select_for_update().get_or_none(
                id=self.id,
                status=OperationStatus.RUNNING,
                step=OperationStep.MOVE,
                worker_token=worker_token,
                lease_expires_at__gt=Now(),
                batch_cursor=expected_cursor,
            )
            if operation is None:
                raise StaleOperationBatch(self.id)
            yield operation
            cls.objects.filter(pk=operation.pk).update(
                batch_cursor=expected_cursor if next_cursor is None else next_cursor,
                lease_expires_at=Now() + lease_duration if operation.worker_token else None,
                retries_without_progress=0,
                date_updated=Now(),
            )


@cell_silo_model
class IssueMergeOperation(BaseIssueOperation):
    # Source issues are deleted by a successful merge. Keep their original IDs.
    source_group_ids = ArrayField(BoundedBigIntegerField())
    destination_group_id = BoundedBigIntegerField()
    # A snapshot for the Merged Issues view. The merge itself moves by source issue ID.
    source_hashes_at_acceptance = ArrayField(models.CharField(max_length=32), default=list)
    sample_event_ids_by_source = models.JSONField(default=dict)

    class Meta(BaseIssueOperation.Meta):
        app_label = "sentry"
        db_table = "sentry_issuemergeoperation"

    def check_for_snuba_completion(self) -> SnubaCompletion:
        from sentry.issues.merge_completion import merge_samples_on_destination

        samples = self.sample_event_ids_by_source
        # A null sample means the source had no retained events. A missing source
        # means sampling never returned a result, so we cannot verify its move.
        if not self.source_group_ids or samples.keys() != {
            str(source_id) for source_id in self.source_group_ids
        }:
            return SnubaCompletion.UNVERIFIABLE
        retained = [sample for sample in samples.values() if sample is not None]
        if not retained or merge_samples_on_destination(
            self.project, self.destination_group_id, retained
        ):
            return SnubaCompletion.CONFIRMED
        return SnubaCompletion.PENDING

    def on_snuba_completion(self) -> bool:
        # Keep the saved end_merge command until Snuba confirms the move.
        return self.update_if_waiting_for_snuba(status=OperationStatus.COMPLETE, batch_cursor={})


@cell_silo_model
class IssueUnmergeOperation(BaseIssueOperation):
    source_group_id = BoundedBigIntegerField()
    # GroupHash.hash values selected in a single unmerge request.
    group_hashes = ArrayField(models.CharField(max_length=32))
    destination_group_id = BoundedBigIntegerField(null=True)

    class Meta(BaseIssueOperation.Meta):
        app_label = "sentry"
        db_table = "sentry_issueunmergeoperation"

    def check_for_snuba_completion(self) -> SnubaCompletion:
        from sentry.issues.merge_completion import unmerge_source_has_events

        hashes = sorted(set(self.group_hashes))
        if not hashes or self.destination_group_id is None or self.historical_cutoff is None:
            return SnubaCompletion.PENDING
        owned = GroupHash.objects.filter(
            project_id=self.project_id, group_id=self.destination_group_id, hash__in=hashes
        ).count()
        # The hashes can already point at the destination while Snuba is still moving events.
        if owned != len(hashes) or unmerge_source_has_events(
            self.project, self.source_group_id, hashes, self.historical_cutoff
        ):
            return SnubaCompletion.PENDING
        return SnubaCompletion.CONFIRMED

    def on_snuba_completion(self) -> bool:
        from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records

        if not self.update_if_waiting_for_snuba(step=OperationStep.REFRESH_SOURCE, batch_cursor={}):
            return False
        refresh_unmerge_source_group_records.delay(self.project_id, self.id)
        return True


def release_claim(
    operation: IssueMergeOperation | IssueUnmergeOperation, token: UUID, status: OperationStatus
) -> None:
    """Release only the batch this worker read. A newer batch may own the same operation."""
    type(operation).objects.filter(
        project_id=operation.project_id,
        id=operation.id,
        status=OperationStatus.RUNNING,
        step=OperationStep.MOVE,
        worker_token=token,
        lease_expires_at__gt=Now(),
        batch_cursor=operation.batch_cursor,
        destination_group_id=operation.destination_group_id,
    ).update(status=status, worker_token=None, lease_expires_at=None, date_updated=Now())


class UnfinishedIssueOperations(NamedTuple):
    merges: list[IssueMergeOperation]
    unmerges: list[IssueUnmergeOperation]


def unfinished_operations_for_group(*, project_id: int, group_id: int) -> UnfinishedIssueOperations:
    merges = IssueMergeOperation.objects.filter(
        Q(source_group_ids__contains=[group_id]) | Q(destination_group_id=group_id),
        project_id=project_id,
        status__in=UNFINISHED_STATUSES,
    )
    unmerges = IssueUnmergeOperation.objects.filter(
        Q(source_group_id=group_id) | Q(destination_group_id=group_id),
        project_id=project_id,
        status__in=UNFINISHED_STATUSES,
    )
    return UnfinishedIssueOperations(merges=list(merges), unmerges=list(unmerges))
