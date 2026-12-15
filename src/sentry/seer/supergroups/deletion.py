from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

from django.db import transaction

from sentry import features
from sentry.deletions.tasks.seer import delete_seer_supergroup_embeddings
from sentry.utils.iterators import chunked
from sentry.viewer_context import ViewerContext, get_viewer_context

if TYPE_CHECKING:
    from sentry.models.group import Group
    from sentry.models.project import Project


@dataclass
class _EmbeddingDeletionBatch:
    organization_id: int
    project_id: int
    enabled: bool
    viewer_context: ViewerContext | None
    group_ids: list[int] = field(default_factory=list)
    closed: bool = False


_current_batch: ContextVar[_EmbeddingDeletionBatch | None] = ContextVar(
    "supergroup_embedding_deletion_batch", default=None
)


@contextmanager
def batch_seer_embedding_deletions(project: Project) -> Generator[None]:
    """Combine committed deletions from one project while this scope is open."""
    batch = _EmbeddingDeletionBatch(
        organization_id=project.organization_id,
        project_id=project.id,
        enabled=features.has("organizations:supergroups-embedding-deletion", project.organization),
        viewer_context=get_viewer_context(),
    )
    context = copy_context()
    token = _current_batch.set(batch)
    try:
        yield
    finally:
        _current_batch.reset(token)
        batch.closed = True
        # Deletion queries have no ORDER BY, so ids arrive in arbitrary order; sort for stable batches.
        for group_ids in chunked(sorted(batch.group_ids), 1000):
            context.run(
                delete_seer_supergroup_embeddings.delay,
                batch.organization_id,
                batch.project_id,
                group_ids,
            )


def schedule_seer_embedding_deletion(group: Group, *, using: str) -> None:
    """Called by Group's post_delete hook, including ordinary ORM deletions."""
    batch = _current_batch.get()
    if (
        batch is not None
        and batch.project_id == group.project_id
        and batch.viewer_context == get_viewer_context()
    ):
        if not batch.enabled:
            return
        organization_id = batch.organization_id
    else:
        organization = group.project.organization
        if not features.has("organizations:supergroups-embedding-deletion", organization):
            return
        organization_id = organization.id
        batch = None

    group_id = group.id
    project_id = group.project_id

    def on_commit() -> None:
        if batch is not None and not batch.closed:
            batch.group_ids.append(group_id)
        else:
            delete_seer_supergroup_embeddings.delay(organization_id, project_id, [group_id])

    transaction.on_commit(partial(copy_context().run, on_commit), using=using)
