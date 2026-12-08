import logging
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial

from django.db import router, transaction
from taskbroker_client.state import current_task

from sentry.issues.models.issuemergeoperation import IssueMergeOperation, IssueUnmergeOperation

logger = logging.getLogger(__name__)


def operation_log_fields(
    operation: IssueMergeOperation | IssueUnmergeOperation,
) -> dict[str, object]:
    task = current_task()
    fields: dict[str, object] = {
        "operation_id": operation.id,
        "project_id": operation.project_id,
        "destination_group_id": operation.destination_group_id,
    }
    if task is not None:
        fields["activation_id"] = task.id
    if isinstance(operation, IssueMergeOperation):
        fields["kind"] = "merge"
        fields["source_count"] = len(operation.source_group_ids)
        index = operation.batch_cursor.get("source_index")
        if index is not None and 0 <= index < len(operation.source_group_ids):
            fields["source_index"] = index
            fields["source_group_id"] = operation.source_group_ids[index]
    else:
        fields.update(kind="unmerge", source_group_id=operation.source_group_id)
    return fields


def log_operation(
    operation: IssueMergeOperation | IssueUnmergeOperation,
    event: str,
    *,
    level: int = logging.INFO,
    **fields: object,
) -> None:
    """Publish progress only if the transaction that recorded it commits."""
    extra = {**operation_log_fields(operation), **fields}
    transaction.on_commit(
        partial(logger.log, level, event, extra=extra), using=router.db_for_write(type(operation))
    )


@contextmanager
def log_worker_errors(
    operation: IssueMergeOperation | IssueUnmergeOperation, stage: str
) -> Iterator[None]:
    try:
        yield
    except Exception:
        logger.exception(
            "issue_move.worker_error", extra={**operation_log_fields(operation), "stage": stage}
        )
        raise
