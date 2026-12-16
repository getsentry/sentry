from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Annotated, NotRequired, TypedDict
from uuid import uuid4

import rest_framework
from django.db import router, transaction

from sentry import eventstream
from sentry.api.helpers.creator import CreatorReference
from sentry.apidocs.descriptions import ApiDescription
from sentry.issues.grouptype import GroupCategory
from sentry.issues.merge_conflicts import (
    OperationReceipt,
    check_move_conflicts,
    merge_conflict_checks_enabled,
)
from sentry.issues.merge_logging import log_operation
from sentry.issues.merge_tracking import create_merge_operation, uses_resumable_issue_operations
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.project import Project
from sentry.tasks.merge import start_merge_groups
from sentry.tasks.run_merge_operation import run_merge_operation
from sentry.types.activity import ActivityType

logger = logging.getLogger(__name__)


class MergedGroup(TypedDict):
    operation: NotRequired[
        Annotated[OperationReceipt, ApiDescription("The recorded merge operation")]
    ]
    parent: Annotated[str, ApiDescription("ID of the issue the other issues were merged into")]
    children: Annotated[
        list[str], ApiDescription("IDs of the issues that were merged into the parent issue")
    ]


def handle_merge(
    group_list: Sequence[Group],
    project_lookup: Mapping[int, Project],
    creator: CreatorReference,
) -> MergedGroup:
    """
    Merge a list of groups into a single group.

    Returns a dict with the primary group id and a list of the merged group ids.
    """
    if any(group.issue_category != GroupCategory.ERROR for group in group_list):
        raise rest_framework.exceptions.ValidationError(detail="Only error issues can be merged.")

    # Sort by:
    # 1) Earliest first-seen time.
    # 2) On tie: Higher times-seen (# of associated events)
    # 3) On double-tie: Lower id.
    group_list_sorted = sorted(
        group_list,
        key=lambda g: (g.first_seen, -g.times_seen, g.id),
    )
    primary_group, groups_to_merge = group_list_sorted[0], group_list_sorted[1:]

    group_ids_to_merge = [g.id for g in groups_to_merge]
    project = project_lookup[primary_group.project_id]
    use_resumable_worker = uses_resumable_issue_operations(project)
    if use_resumable_worker and merge_conflict_checks_enabled(project):
        check_move_conflicts(
            project.id, [primary_group.id, *group_ids_to_merge], merge_destination=primary_group.id
        )
    eventstream_state = eventstream.backend.start_merge(
        project.id, group_ids_to_merge, primary_group.id, primary_group.first_seen
    )
    with transaction.atomic(using=router.db_for_write(Group)):
        operation = None
        if use_resumable_worker:
            operation = create_merge_operation(
                project, group_ids_to_merge, primary_group.id, creator, eventstream_state
            )
        Group.objects.filter(id__in=group_ids_to_merge).update(
            status=GroupStatus.PENDING_MERGE, substatus=None
        )

    if operation is not None:
        log_operation(operation, "issue_merge.operation_created")
        try:
            run_merge_operation.delay(project.id, operation.id)
        except Exception:
            # Maintenance retries queued operations if dispatch fails.
            logger.exception(
                "issue_merge.dispatch_failed",
                extra={"project_id": project.id, "operation_id": operation.id},
            )
    else:
        start_merge_groups.delay(
            from_object_ids=group_ids_to_merge,
            to_object_id=primary_group.id,
            transaction_id=uuid4().hex,
            eventstream_state=eventstream_state,
        )

    Activity.objects.create(
        project=project_lookup[primary_group.project_id],
        group=primary_group,
        type=ActivityType.MERGE.value,
        user_id=creator["created_by_id"],
        data={"issues": [{"id": c.id} for c in groups_to_merge]},
    )

    result = MergedGroup(
        parent=str(primary_group.id),
        children=[str(g.id) for g in groups_to_merge],
    )
    if operation is not None:
        result["operation"] = OperationReceipt(kind="merge", id=str(operation.id))
    return result
