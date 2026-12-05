import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, TypedDict

from django.db.models.functions import Now

from sentry import features
from sentry.api.helpers.creator import CreatorReference
from sentry.issues.grouptype import GroupCategory
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.models.group import Group, bulk_get_latest_event_samples
from sentry.models.grouphash import GroupHash
from sentry.models.project import Project
from sentry.seer.similarity.utils import project_uses_seer_similarity

logger = logging.getLogger(__name__)


class OperationKwargs(TypedDict, total=False):
    operation_id: int


def operation_kwargs(operation_id: int | None) -> OperationKwargs:
    # Workers from the previous deploy only understand the original task payload.
    return {"operation_id": operation_id} if operation_id is not None else {}


def uses_legacy_similarity(project: Project) -> bool:
    return features.has(
        "projects:similarity-indexing", project
    ) and not project_uses_seer_similarity(project)


def record_merge_request(
    project: Project,
    source_ids: list[int],
    destination_id: int,
    creator: CreatorReference,
    eventstream_state: Mapping[str, Any],
    *,
    admitted: bool = False,
) -> IssueMergeOperation | None:
    # Admission already checked that this project can use the resumable worker.
    if not admitted and (
        not features.has("organizations:resumable-issue-merge", project.organization)
        or uses_legacy_similarity(project)
    ):
        return None
    hashes = GroupHash.objects.filter(project=project, group_id__in=source_ids)
    return IssueMergeOperation.objects.create(
        project=project,
        admitted=admitted,
        source_group_ids=source_ids,
        destination_group_id=destination_id,
        actor_id=creator["created_by_id"],
        service_account_id=creator["created_by_service_account_id"],
        source_hashes_at_acceptance=list(hashes.values_list("hash", flat=True)),
        batch_cursor={"eventstream_state": eventstream_state},
    )


def record_unmerge_request(
    source: Group, hashes: Sequence[str], creator: CreatorReference, *, admitted: bool = False
) -> IssueUnmergeOperation | None:
    if source.issue_category != GroupCategory.ERROR or (
        not admitted
        and (
            not features.has("organizations:resumable-issue-unmerge", source.project.organization)
            or uses_legacy_similarity(source.project)
        )
    ):
        return None
    return IssueUnmergeOperation.objects.create(
        project_id=source.project_id,
        source_group_id=source.id,
        admitted=admitted,
        status=OperationStatus.WAITING_FOR_SLOT if admitted else OperationStatus.QUEUED,
        group_hashes=list(hashes),
        # An explicit starting position distinguishes a missed first dispatch from a
        # tracking-only unmerge, which had no resumable cursor or worker lease.
        batch_cursor={"position": None},
        actor_id=creator["created_by_id"],
        service_account_id=creator["created_by_service_account_id"],
    )


def record_progress(
    model: type[IssueMergeOperation] | type[IssueUnmergeOperation],
    project_id: int,
    operation_id: int | None,
    *,
    status: OperationStatus = OperationStatus.MOVING,
    **fields: Any,
) -> None:
    if operation_id is None:
        return
    model.objects.filter(
        id=operation_id,
        project_id=project_id,
        status__in=(OperationStatus.QUEUED, OperationStatus.MOVING),
    ).update(status=status, date_updated=Now(), **fields)


def record_local_move_completion(
    model: type[IssueMergeOperation] | type[IssueUnmergeOperation],
    project_id: int,
    operation_id: int | None,
    cutoff: datetime | None,
) -> None:
    """Record that the worker finished its Postgres batches.

    With the eventstream cutoff, the operation can start waiting for Snuba.
    Without it, the operation needs attention.
    """
    if cutoff is None:
        record_progress(model, project_id, operation_id, status=OperationStatus.NEEDS_ATTENTION)
    else:
        record_progress(
            model,
            project_id,
            operation_id,
            historical_cutoff=cutoff,
            status=OperationStatus.WAITING_FOR_SNUBA,
            # All local batches have finished, so there is no cursor to resume or claim to hold.
            batch_cursor={},
            worker_token=None,
            lease_expires_at=None,
        )


def record_merge_sample_events(operation_id: int) -> None:
    """Save one event ID per source issue before the merge deletes those issues.

    Save each event's UTC day so the completion check can limit its search in
    the destination to the days containing the sampled events.
    """
    unsampled = IssueMergeOperation.objects.filter(
        id=operation_id,
        status__in=(OperationStatus.QUEUED, OperationStatus.MOVING),
        sample_event_ids_by_source={},
    )
    operation = unsampled.values_list("project_id", "source_group_ids").get_or_none()
    if operation is None:
        return

    project_id, source_group_ids = operation
    try:
        samples = get_merge_samples(project_id, source_group_ids)
    except Exception:
        logger.exception(
            "merge.tracking.sample_failed",
            extra={"project_id": project_id, "operation_id": operation_id},
        )
        return

    unsampled.update(sample_event_ids_by_source=samples, date_updated=Now())


def get_merge_samples(
    project_id: int, source_group_ids: Sequence[int]
) -> dict[str, dict[str, str] | None]:
    sources = list(
        Group.objects.filter(project_id=project_id, id__in=source_group_ids).select_related(
            "project"
        )
    )
    samples = bulk_get_latest_event_samples(sources)
    # A null sample means Snuba found no event to wait for. A missing source ID
    # means its Postgres row was already gone, so we cannot verify its move.
    return {str(source.id): samples.get(source.id) for source in sources}
