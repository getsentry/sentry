from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from typing import Annotated, Literal, TypedDict

from django.db import router, transaction
from django.db.models import Q
from django.db.models.functions import Now

from sentry import features
from sentry.api.exceptions import ConflictError
from sentry.apidocs.descriptions import ApiDescription
from sentry.issues.merge_tracking import uses_legacy_similarity
from sentry.issues.models.issuemergeoperation import (
    UNFINISHED_STATUSES,
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
    unfinished_unmerges,
)
from sentry.models.group import Group, GroupStatus
from sentry.models.grouphash import GroupHash
from sentry.models.grouptombstone import GroupTombstone
from sentry.models.project import Project


class OperationReceipt(TypedDict):
    kind: Annotated[Literal["merge", "unmerge"], ApiDescription("Type of issue operation")]
    id: Annotated[str, ApiDescription("ID of the operation within its type")]


def merge_conflict_checks_enabled(project: Project) -> bool:
    org = project.organization
    return (
        features.has("organizations:issue-merge-conflict-checks", org)
        and features.has("organizations:resumable-issue-merge", org)
        and features.has("organizations:resumable-issue-unmerge", org)
        and not uses_legacy_similarity(project)
    )


def lock_groups_for_move(project_id: int, group_ids: Collection[int]) -> None:
    statuses = lock_groups_and_check_reprocessing(project_id, group_ids)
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
        )
        for status in statuses
    ):
        raise ConflictError("An issue is no longer available to move.")


def lock_groups_and_check_reprocessing(project_id: int, group_ids: Collection[int]) -> list[int]:
    rows = list(
        Group.objects.select_for_update()
        .filter(project_id=project_id, id__in=group_ids)
        .order_by("id")
        .values_list("status", "data")
    )
    # A replacement keeps the issue's original status. Reprocessing still needs both
    # rows until its final transaction deletes the original and clears this marker.
    originals = {
        data["_reprocessing_old_group_id"]
        for _, data in rows
        if data and data.get("_reprocessing_old_group_id") is not None
    }
    statuses = [status for status, _ in rows]
    if GroupStatus.REPROCESSING in statuses or (
        originals
        and Group.objects.filter(
            project_id=project_id, id__in=originals, status=GroupStatus.REPROCESSING
        ).exists()
    ):
        raise ConflictError("An issue in this request is being reprocessed.")
    return statuses


def check_move_conflicts(
    project_id: int,
    group_ids: Sequence[int],
    *,
    merge_destination: int | None = None,
    unmerge_source: int | None = None,
) -> None:
    """A survivor can receive multiple merges. A source can have multiple disjoint unmerges."""
    merges = IssueMergeOperation.objects.filter(
        project_id=project_id, status__in=UNFINISHED_STATUSES
    )
    unmerges = unfinished_unmerges(project_id)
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
def protect_merge(project: Project, sources: list[int], destination: int) -> Iterator[bool]:
    if not merge_conflict_checks_enabled(project):
        yield False
        return
    group_ids = [destination, *sources]
    with transaction.atomic(using=router.db_for_write(Group)):
        lock_groups_for_move(project.id, group_ids)
        check_move_conflicts(project.id, group_ids, merge_destination=destination)
        yield True


@contextmanager
def protect_destructive_action(
    project: Project, group_ids: Sequence[int], *, deleting: bool = False
) -> Iterator[None]:
    if not group_ids or not merge_conflict_checks_enabled(project):
        yield
        return
    with transaction.atomic(using=router.db_for_write(Group)):
        lock_groups_and_check_reprocessing(project.id, group_ids)
        if deleting:
            # Snuba has moved these events. Deleting the source supersedes its refresh.
            IssueUnmergeOperation.objects.filter(
                project_id=project.id,
                source_group_id__in=group_ids,
                status=OperationStatus.REFRESHING_SOURCE,
            ).exclude(destination_group_id__in=group_ids).update(
                status=OperationStatus.COMPLETE,
                worker_token=None,
                lease_expires_at=None,
                retries_without_progress=0,
                date_updated=Now(),
            )
        check_move_conflicts(project.id, group_ids)
        yield


def check_unmerge_selection(project_id: int, source_id: int, hashes: set[str]) -> None:
    selections = (
        unfinished_unmerges(project_id)
        .filter(source_group_id=source_id)
        .values_list("group_hashes", flat=True)
    )
    # A pending worker may not have locked its fingerprints yet.
    remaining = set(
        GroupHash.objects.filter(
            project_id=project_id, group_id=source_id, state=GroupHash.State.UNLOCKED
        ).values_list("hash", flat=True)
    )
    for pending in selections:
        remaining.difference_update(pending)
    if not hashes or not hashes <= remaining:
        raise ConflictError("Some selected fingerprints are no longer available to unmerge.")
    if not remaining - hashes:
        raise ConflictError("At least one fingerprint must stay on the source issue.")


def pending_fingerprints(project_id: int, group_id: int) -> dict[str, OperationReceipt]:
    pending: dict[str, OperationReceipt] = {}
    for operation_id, hashes in IssueMergeOperation.objects.filter(
        project_id=project_id,
        destination_group_id=group_id,
        status__in=UNFINISHED_STATUSES,
    ).values_list("id", "source_hashes_at_acceptance"):
        pending.update({h: OperationReceipt(id=str(operation_id), kind="merge") for h in hashes})
    for operation_id, hashes in (
        unfinished_unmerges(project_id)
        .filter(source_group_id=group_id)
        .values_list("id", "group_hashes")
    ):
        pending.update({h: OperationReceipt(id=str(operation_id), kind="unmerge") for h in hashes})
    return pending
