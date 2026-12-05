from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from typing import Literal, TypedDict

from django.db import router, transaction
from django.db.models import Q

from sentry import features
from sentry.api.exceptions import ConflictError
from sentry.issues.merge_tracking import uses_legacy_similarity
from sentry.issues.models.issuemergeoperation import (
    UNFINISHED_STATUSES,
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.models.group import Group, GroupStatus
from sentry.models.grouphash import GroupHash
from sentry.models.grouptombstone import GroupTombstone
from sentry.models.project import Project

UNMERGES_PER_SOURCE = 2


class OperationReceipt(TypedDict):
    kind: Literal["merge", "unmerge"]
    id: str


def admission_enabled(project: Project) -> bool:
    org = project.organization
    return (
        features.has("organizations:issue-merge-admission", org)
        and features.has("organizations:resumable-issue-merge", org)
        and features.has("organizations:resumable-issue-unmerge", org)
        and not uses_legacy_similarity(project)
    )


def lock_groups_for_move(project_id: int, group_ids: Collection[int]) -> None:
    rows = Group.objects.select_for_update().filter(project_id=project_id, id__in=group_ids)
    statuses = list(rows.order_by("id").values_list("status", flat=True))
    if GroupTombstone.objects.filter(
        project_id=project_id, previous_group_id__in=group_ids
    ).exists():
        raise ConflictError("An issue in this request is being discarded.")
    if len(statuses) != len(group_ids) or any(
        status
        in (
            GroupStatus.PENDING_DELETION,
            GroupStatus.DELETION_IN_PROGRESS,
            GroupStatus.PENDING_MERGE,
            GroupStatus.REPROCESSING,
        )
        for status in statuses
    ):
        raise ConflictError("An issue is no longer available to move.")


def check_move_conflicts(
    project_id: int,
    group_ids: Sequence[int],
    *,
    merge_destination: int | None = None,
    unmerge_source: int | None = None,
) -> None:
    """A survivor can receive multiple merges. A source can have multiple disjoint unmerges."""
    merges = IssueMergeOperation.objects.filter(
        project_id=project_id, admitted=True, status__in=UNFINISHED_STATUSES
    )
    unmerges = IssueUnmergeOperation.objects.filter(
        project_id=project_id, admitted=True, status__in=UNFINISHED_STATUSES
    )
    if (
        merges.filter(
            Q(source_group_ids__overlap=list(group_ids))
            | Q(destination_group_id__in=[id for id in group_ids if id != merge_destination])
        ).exists()
        or unmerges.filter(
            Q(destination_group_id__in=group_ids)
            | Q(source_group_id__in=[id for id in group_ids if id != unmerge_source])
        ).exists()
    ):
        raise ConflictError("An issue in this request has an unfinished merge or unmerge.")


@contextmanager
def admit_merge(project: Project, sources: list[int], destination: int) -> Iterator[bool]:
    if not admission_enabled(project):
        yield False
        return
    group_ids = [destination, *sources]
    with transaction.atomic(using=router.db_for_write(Group)):
        lock_groups_for_move(project.id, group_ids)
        check_move_conflicts(project.id, group_ids, merge_destination=destination)
        yield True


@contextmanager
def protect_destructive_action(project: Project, group_ids: Sequence[int]) -> Iterator[None]:
    if not group_ids or not admission_enabled(project):
        yield
        return
    with transaction.atomic(using=router.db_for_write(Group)):
        list(
            Group.objects.select_for_update()
            .filter(project_id=project.id, id__in=group_ids)
            .order_by("id")
            .values_list("id", flat=True)
        )
        check_move_conflicts(project.id, group_ids)
        yield


def available_hashes(project_id: int, source_id: int) -> set[str]:
    return set(
        GroupHash.objects.filter(
            project_id=project_id, group_id=source_id, state=GroupHash.State.UNLOCKED
        ).values_list("hash", flat=True)
    )


def check_unmerge_selection(project_id: int, source_id: int, hashes: set[str]) -> None:
    selections = IssueUnmergeOperation.objects.filter(
        project_id=project_id,
        source_group_id=source_id,
        admitted=True,
        status__in=UNFINISHED_STATUSES,
    ).values_list("group_hashes", flat=True)
    remaining = available_hashes(project_id, source_id)
    for pending in selections:
        remaining.difference_update(pending)
    if not hashes or not hashes <= remaining:
        raise ConflictError("Some selected fingerprints are no longer available to unmerge.")
    if not remaining - hashes:
        raise ConflictError("At least one fingerprint must stay on the source issue.")


def take_unmerge_slots(project_id: int, source_id: int) -> list[int]:
    """Called with the source row locked, so admissions and slot releases agree on capacity."""
    operations = IssueUnmergeOperation.objects.filter(
        project_id=project_id,
        source_group_id=source_id,
        admitted=True,
        status__in=UNFINISHED_STATUSES,
    )
    running = operations.exclude(status=OperationStatus.WAITING_FOR_SLOT)
    slots = UNMERGES_PER_SOURCE - running.count()
    if slots <= 0:
        return []
    remaining = available_hashes(project_id, source_id)
    for selected in running.values_list("group_hashes", flat=True):
        remaining.difference_update(selected)
    ready = []
    for op in operations.filter(status=OperationStatus.WAITING_FOR_SLOT).order_by(
        "date_added", "id"
    ):
        hashes = set(op.group_hashes)
        if not hashes <= remaining or not remaining - hashes:
            op.update(status=OperationStatus.UNABLE_TO_START)
            continue
        remaining.difference_update(hashes)
        op.update(status=OperationStatus.QUEUED)
        ready.append(op.id)
        if len(ready) == slots:
            break
    return ready


def pending_fingerprints(project_id: int, group_id: int) -> dict[str, OperationReceipt]:
    pending: dict[str, OperationReceipt] = {}
    for operation_id, hashes in IssueMergeOperation.objects.filter(
        project_id=project_id,
        destination_group_id=group_id,
        admitted=True,
        status__in=UNFINISHED_STATUSES,
    ).values_list("id", "source_hashes_at_acceptance"):
        pending.update({h: OperationReceipt(id=str(operation_id), kind="merge") for h in hashes})
    for operation_id, hashes in IssueUnmergeOperation.objects.filter(
        project_id=project_id,
        source_group_id=group_id,
        admitted=True,
        status__in=UNFINISHED_STATUSES,
    ).values_list("id", "group_hashes"):
        pending.update({h: OperationReceipt(id=str(operation_id), kind="unmerge") for h in hashes})
    return pending
