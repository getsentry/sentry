from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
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
from sentry.issues.merge_completion import (
    SnubaCompletion,
    check_destination_samples,
    check_unmerge_source,
)
from sentry.models.grouphash import GroupHash
from sentry.snuba.referrer import Referrer


class OperationStatus(models.TextChoices):
    QUEUED = "queued"
    MOVING = "moving"
    WAITING_FOR_SNUBA = "waiting_for_snuba"
    REFRESHING_SOURCE = "refreshing_source"
    COMPLETE = "complete"
    NEEDS_ATTENTION = "needs_attention"


class OperationFailureReason(models.TextChoices):
    MOVE_RETRIES_EXHAUSTED = "move_retries_exhausted"
    SOURCE_REFRESH_RETRIES_EXHAUSTED = "source_refresh_retries_exhausted"
    SNUBA_MOVE_CONFIRMATION_TIMED_OUT = "snuba_move_confirmation_timed_out"
    SELECTED_FINGERPRINTS_UNAVAILABLE = "selected_fingerprints_unavailable"
    NO_UNLOCKED_FINGERPRINT_WOULD_REMAIN = "no_unlocked_fingerprint_would_remain"
    DESTINATION_MISSING = "destination_missing"
    NO_MATCHING_EVENTS = "no_matching_events"
    END_MERGE_UNSUPPORTED = "end_merge_unsupported"
    END_UNMERGE_INPUTS_MISSING = "end_unmerge_inputs_missing"
    SOURCE_ISSUE_MISSING_DURING_REFRESH = "source_issue_missing_during_refresh"
    SOURCE_MISSING = "source_missing"
    LEGACY_KILLSWITCH = "legacy_killswitch"
    HISTORICAL_CUTOFF_MISSING = "historical_cutoff_missing"


REFRESH_READY_TO_CLAIM = Q(status=OperationStatus.REFRESHING_SOURCE) & (
    Q(lease_expires_at__isnull=True) | Q(lease_expires_at__lte=Now())
)


UNFINISHED_STATUSES = (
    OperationStatus.QUEUED,
    OperationStatus.MOVING,
    OperationStatus.WAITING_FOR_SNUBA,
    OperationStatus.REFRESHING_SOURCE,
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
    failure_reason = models.CharField(max_length=64, choices=OperationFailureReason, null=True)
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
        self, *, lease_duration: timedelta, status: OperationStatus = OperationStatus.MOVING
    ) -> UUID | None:
        """Claim an available worker lease for the requested status."""
        token = uuid4()
        if status == OperationStatus.MOVING:
            eligible = Q(status=OperationStatus.QUEUED) | Q(
                status=OperationStatus.MOVING, lease_expires_at__lte=Now()
            )
        elif status == OperationStatus.REFRESHING_SOURCE:
            eligible = REFRESH_READY_TO_CLAIM
        else:
            return None
        claimed = (
            type(self)
            .objects.filter(eligible, id=self.id)
            .update(
                worker_token=token,
                status=status,
                lease_expires_at=Now() + lease_duration,
                date_updated=Now(),
            )
        )
        return token if claimed else None

    def renew_move_lease(self, worker_token: UUID, lease_duration: timedelta) -> bool:
        """A delayed batch may renew an expired lease until another worker claims it."""
        return (
            type(self)
            .objects.filter(
                project_id=self.project_id,
                pk=self.pk,
                status=OperationStatus.MOVING,
                worker_token=worker_token,
            )
            .update(lease_expires_at=Now() + lease_duration)
            == 1
        )

    def update_if_waiting_for_snuba(self, **fields: Any) -> bool:
        """Return True if this worker moved the operation out of WAITING_FOR_SNUBA.

        Another poll can finish while this worker is querying Snuba. Only the worker
        that updates the row should record completion or queue an unmerge source refresh.
        """
        return (
            type(self)
            .objects.filter(
                project_id=self.project_id,
                id=self.id,
                status=OperationStatus.WAITING_FOR_SNUBA,
            )
            .update(worker_token=None, lease_expires_at=None, date_updated=Now(), **fields)
            == 1
        )

    @contextmanager
    def apply_batch(
        self,
        *,
        worker_token: UUID,
        next_cursor: dict[str, Any] | None = None,
        lease_duration: timedelta,
    ) -> Iterator[Self]:
        """Apply a batch only if the stored cursor still matches this instance.

        Omit next_cursor when another field, such as destination_group_id or status,
        records the progress.
        """
        cls = type(self)
        with transaction.atomic(using=router.db_for_write(cls)):
            operation = cls.objects.select_for_update().get_or_none(
                id=self.id,
                status=OperationStatus.MOVING,
                worker_token=worker_token,
                lease_expires_at__gt=Now(),
                batch_cursor=self.batch_cursor,
            )
            if operation is None:
                raise StaleOperationBatch(self.id)
            yield operation
            cls.objects.filter(pk=operation.pk).update(
                batch_cursor=operation.batch_cursor if next_cursor is None else next_cursor,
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
        if not self.source_group_ids:
            return SnubaCompletion(complete=False)

        samples = self.sample_event_ids_by_source
        retained = []
        for source_id in set(self.source_group_ids):
            key = str(source_id)
            # A missing key means we never sampled this source. A saved null
            # means we checked it and found no retained event to wait for.
            if key not in samples:
                return SnubaCompletion(complete=False)
            sample = samples[key]
            if sample is not None:
                retained.append(sample)

        if not retained:
            return SnubaCompletion(complete=True)
        return check_destination_samples(
            self.project,
            self.destination_group_id,
            retained,
            referrer=Referrer.ISSUES_MERGE_COMPLETION,
        )

    def on_snuba_completion(self) -> bool:
        # Complete the merge and clear the batch cursor holding the end_merge inputs.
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
        hashes = sorted(set(self.group_hashes))
        if not hashes or self.destination_group_id is None or self.historical_cutoff is None:
            return SnubaCompletion(complete=False)
        owned = GroupHash.objects.filter(
            project_id=self.project_id, group_id=self.destination_group_id, hash__in=hashes
        ).count()
        if owned != len(hashes):
            return SnubaCompletion(complete=False)

        # New events can reach the destination as soon as the hashes move. Only
        # events sampled on the source tell us the historical move has run.
        samples = self.batch_cursor.get("samples_by_hash")
        if samples:
            return check_destination_samples(
                self.project,
                self.destination_group_id,
                list(samples.values()),
                referrer=Referrer.ISSUES_UNMERGE_COMPLETION,
            )

        # Operations already in flight when sampling was introduced have no saved events.
        return check_unmerge_source(
            self.project, self.source_group_id, hashes, self.historical_cutoff
        )

    def on_snuba_completion(self) -> bool:
        return self.update_if_waiting_for_snuba(
            status=OperationStatus.REFRESHING_SOURCE, batch_cursor={}
        )


def _claimed_move(
    operation: IssueMergeOperation | IssueUnmergeOperation, token: UUID
) -> models.QuerySet[IssueMergeOperation | IssueUnmergeOperation]:
    return type(operation).objects.filter(
        project_id=operation.project_id,
        id=operation.id,
        status=OperationStatus.MOVING,
        worker_token=token,
    )


def release_claim(operation: IssueMergeOperation | IssueUnmergeOperation, token: UUID) -> bool:
    """Requeue a paused move, even if its lease expired, while this worker still owns it."""
    updated = _claimed_move(operation, token).update(
        status=OperationStatus.QUEUED,
        failure_reason=None,
        worker_token=None,
        lease_expires_at=None,
        date_updated=Now(),
    )
    return updated == 1


def release_claim_with_failure(
    operation: IssueMergeOperation | IssueUnmergeOperation,
    token: UUID,
    *,
    failure_reason: OperationFailureReason,
) -> bool:
    """Record a failure only while the worker holds a live lease on the batch that failed."""
    batch = _claimed_move(operation, token).filter(
        lease_expires_at__gt=Now(),
        batch_cursor=operation.batch_cursor,
        destination_group_id=operation.destination_group_id,
    )
    updated = batch.update(
        status=OperationStatus.NEEDS_ATTENTION,
        failure_reason=failure_reason,
        worker_token=None,
        lease_expires_at=None,
        date_updated=Now(),
    )
    return updated == 1


class UnfinishedIssueOperations(NamedTuple):
    merges: list[IssueMergeOperation]
    unmerges: list[IssueUnmergeOperation]


def unfinished_unmerges(project_id: int) -> models.QuerySet[IssueUnmergeOperation]:
    # The destination and fingerprint locks commit together. A failure before
    # that transaction leaves the source available for a new request.
    return IssueUnmergeOperation.objects.filter(
        project_id=project_id, status__in=UNFINISHED_STATUSES
    ).exclude(status=OperationStatus.NEEDS_ATTENTION, destination_group_id__isnull=True)


def unfinished_operations_for_group(*, project_id: int, group_id: int) -> UnfinishedIssueOperations:
    merges = IssueMergeOperation.objects.filter(
        Q(source_group_ids__contains=[group_id]) | Q(destination_group_id=group_id),
        project_id=project_id,
        status__in=UNFINISHED_STATUSES,
    )
    unmerges = unfinished_unmerges(project_id).filter(
        Q(source_group_id=group_id) | Q(destination_group_id=group_id)
    )
    return UnfinishedIssueOperations(merges=list(merges), unmerges=list(unmerges))
