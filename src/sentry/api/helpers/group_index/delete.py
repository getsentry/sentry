from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Generator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from typing import Literal
from uuid import uuid4

import sentry_sdk
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import audit_log
from sentry.api.base import audit_logger
from sentry.api.utils import to_valid_int_id_list
from sentry.apidocs.response_types import ValidationErrorResponse
from sentry.deletions.defaults.group import GROUP_CHUNK_SIZE
from sentry.deletions.tasks.groups import delete_groups_for_project
from sentry.exceptions import InvalidSearchQuery
from sentry.issues.merge_conflicts import protect_destructive_action
from sentry.models.group import Group, GroupStatus
from sentry.models.project import Project
from sentry.signals import issue_deleted
from sentry.utils.audit import create_audit_entry
from sentry.utils.iterators import chunked
from sentry.viewer_context import get_viewer_context, viewer_context_scope

from . import BULK_MUTATION_LIMIT, SearchFunction
from .validators import ValidationError

delete_logger = logging.getLogger("sentry.deletions.api")


def delete_group_list(
    request: Request,
    projects: Sequence[Project],
    group_list: Sequence[Group],
) -> None:
    """Mark every selected issue pending deletion before scheduling the per-project tasks."""
    if not group_list:
        return

    projects_by_id = {project.id: project for project in projects}
    by_project: dict[int, list[Group]] = defaultdict(list)
    for group in sorted(group_list, key=lambda g: (g.times_seen, g.id)):
        if group.project_id not in projects_by_id:
            raise ValueError("Issue does not belong to a selected project")
        by_project[group.project_id].append(group)

    with ExitStack() as locks:
        for project_id in sorted(by_project):
            locks.enter_context(
                protect_destructive_action(
                    projects_by_id[project_id],
                    [g.id for g in by_project[project_id]],
                    deleting=True,
                )
            )
        Group.objects.filter(project_id__in=by_project, id__in=[g.id for g in group_list]).exclude(
            status__in=[GroupStatus.PENDING_DELETION, GroupStatus.DELETION_IN_PROGRESS]
        ).update(status=GroupStatus.PENDING_DELETION, substatus=None)

    # A retry skips issues already pending deletion. Audit every project before
    # an enqueue failure can interrupt the request.
    deletions = []
    for project_id in sorted(by_project):
        project = projects_by_id[project_id]
        groups = by_project[project_id]
        transaction_id = uuid4().hex
        create_audit_entries(request, project, groups, "delete", transaction_id)
        deletions.append((project, [g.id for g in groups], transaction_id))

    for project, group_ids, transaction_id in deletions:
        schedule_project_deletion(project, group_ids, transaction_id)


def schedule_project_deletion(project: Project, group_ids: list[int], transaction_id: str) -> None:
    delete_logger.info(
        "object.delete.api",
        extra={
            "objects": group_ids,
            "project_id": project.id,
            "transaction_id": transaction_id,
        },
    )
    # The tags can be used if we want to find errors for when a task fails
    sentry_sdk.set_tags(
        {
            "project_id": project.id,
            "transaction_id": transaction_id,
            "group_deletion_project_id": project.id,
            "group_deletion_group_ids": str(group_ids),
        },
    )

    # Schedule a task per GROUP_CHUNK_SIZE batch of groups
    with project_viewer_context(project):
        schedule_group_deletion_tasks(project.id, group_ids, transaction_id)


@contextmanager
def project_viewer_context(project: Project) -> Generator[None]:
    """Scope the request's viewer context to `project` so that tasks scheduled inside inherit it."""
    viewer_context = get_viewer_context()
    if viewer_context is None:
        yield
        return
    with viewer_context_scope(
        replace(
            viewer_context,
            organization_id=project.organization_id,
            project_id=project.id,
        )
    ):
        yield


def schedule_group_deletion_tasks(
    project_id: int, group_ids: list[int], transaction_id: str | None = None
) -> int:
    """Schedule tasks to delete groups in batches of GROUP_CHUNK_SIZE.

    :param project_id: The project ID.
    :param group_ids: The list of group IDs to delete.
    :param transaction_id: The transaction ID.
    :return: The total number of tasks scheduled.
    """
    total_tasks = 0
    for group_id_chunk in chunked(group_ids, GROUP_CHUNK_SIZE):
        delete_groups_for_project.apply_async(
            kwargs={
                "project_id": project_id,
                "object_ids": group_id_chunk,
                "transaction_id": transaction_id or uuid4().hex,
            }
        )
        total_tasks += 1
    return total_tasks


def create_audit_entries(
    request: Request,
    project: Project,
    group_list: Sequence[Group],
    delete_type: Literal["delete", "discard"],
    transaction_id: str,
) -> None:
    for group in group_list:
        create_audit_entry(
            request=request,
            transaction_id=transaction_id,
            logger=audit_logger,
            organization_id=project.organization_id,
            target_object=group.id,
            event=audit_log.get_event_id("ISSUE_DELETE"),
            data={
                "issue_id": group.id,
                "project_slug": project.slug,
            },
        )

        issue_deleted.send_robust(
            group=group, user=request.user, delete_type=delete_type, sender=delete_group_list
        )


def schedule_tasks_to_delete_groups(
    request: Request,
    projects: Sequence[Project],
    organization_id: int,
    search_fn: SearchFunction | None = None,
) -> Response[None] | Response[ValidationErrorResponse]:
    """
    `search_fn` refers to the `search.query` method with the appropriate
    project, org, environment, and search params already bound
    """
    try:
        group_ids = to_valid_int_id_list("id", request.GET.getlist("id"))
    except DRFValidationError as exc:
        return Response({"detail": exc.detail}, status=400)
    group_list: list[Group] = []
    if group_ids:
        group_list = list(
            Group.objects.filter(
                project__in=projects,
                project__organization_id=organization_id,
                id__in=set(group_ids),
            ).exclude(status__in=[GroupStatus.PENDING_DELETION, GroupStatus.DELETION_IN_PROGRESS])
        )
    elif search_fn:
        try:
            cursor_result, _ = search_fn(
                {
                    "limit": BULK_MUTATION_LIMIT,
                    "paginator_options": {"max_limit": BULK_MUTATION_LIMIT},
                }
            )
        except ValidationError as exc:
            return Response({"detail": str(exc)}, status=400)
        except InvalidSearchQuery:
            return Response({"detail": "Invalid search query."}, status=400)

        group_list = list(cursor_result)

    delete_group_list(request, projects, group_list)

    return Response(status=204)
