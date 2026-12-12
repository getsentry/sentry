import contextlib
import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from taskbroker_client.retry import Retry
from urllib3.exceptions import HTTPError

from sentry.seer.signed_seer_api import (
    SeerViewerContext,
    make_supergroups_delete_by_group_ids_request,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import deletion_tasks
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_RETRY_DELAY_S = 30
# make_seer_request raises HTTPError for retryable (5xx, 429) errors and ClientError for permanent 4xx errors.
_RETRY_ON = (HTTPError,)


@instrumented_task(
    name="sentry.deletions.delete_seer_supergroup_embeddings",
    namespace=deletion_tasks,
    retry=Retry(times=_MAX_RETRIES, delay=_RETRY_DELAY_S, on=_RETRY_ON),
    silo_mode=SiloMode.CELL,
)
def delete_seer_supergroup_embeddings(
    organization_id: int, project_id: int, group_ids: Sequence[int]
) -> None:
    from sentry.seer.code_review.utils import ClientError

    viewer_context = get_viewer_context() or ViewerContext(actor=Actor(type=ActorType.SYSTEM))
    with viewer_context_scope(
        replace(viewer_context, organization_id=organization_id, project_id=project_id)
    ):
        response = make_supergroups_delete_by_group_ids_request(
            {"project_id": project_id, "group_ids": group_ids}
        )
    if response.status >= 500 or response.status == 429:
        raise HTTPError(f"Seer embedding deletion returned retryable status {response.status}")
    if response.status >= 400:
        raise ClientError(f"Seer embedding deletion returned client error {response.status}")


@instrumented_task(
    name="sentry.deletions.seer_notify_repository_deleted",
    namespace=deletion_tasks,
    retry=Retry(times=_MAX_RETRIES, delay=_RETRY_DELAY_S, on=_RETRY_ON),
    silo_mode=SiloMode.CELL,
)
def notify_seer_repository_deleted(
    organization_id: int,
    repository_id: int,
    provider: str | None,
    repository_name: str,
    **kwargs: Any,
) -> None:
    """
    Notify Seer that a repository was deleted from this Sentry region.
    """
    # imported here to avoid circular imports
    from sentry.seer.code_review.utils import SeerEndpoint, make_seer_request

    viewer_context = SeerViewerContext(organization_id=organization_id)
    scope: contextlib.AbstractContextManager[None] = contextlib.nullcontext()
    if get_viewer_context() is None:
        scope = viewer_context_scope(
            ViewerContext(actor=Actor(type=ActorType.SYSTEM), organization_id=organization_id)
        )

    with scope:
        make_seer_request(
            path=SeerEndpoint.REPOSITORY_OFFBOARD.value,
            payload={
                "organization_id": organization_id,
                "repository_id": repository_id,
                "provider": provider,
                "repository_name": repository_name,
            },
            viewer_context=viewer_context,
        )
    logger.info(
        "seer.forward_repository_delete.success",
        extra={
            "organization_id": organization_id,
            "repository_id": repository_id,
            "provider": provider,
            "repository_name": repository_name,
        },
    )
