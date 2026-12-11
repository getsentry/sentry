from collections.abc import Sequence
from typing import Annotated, Literal, TypedDict

from django.db.models import Q

from sentry import features
from sentry.api.exceptions import ConflictError
from sentry.apidocs.descriptions import ApiDescription
from sentry.issues.merge_tracking import uses_legacy_similarity
from sentry.issues.models.issuemergeoperation import (
    UNFINISHED_STATUSES,
    IssueMergeOperation,
    unfinished_unmerges,
)
from sentry.models.grouphash import GroupHash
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
