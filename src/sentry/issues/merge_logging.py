import logging

from taskbroker_client.state import current_task

from sentry.issues.models.issuemergeoperation import IssueMergeOperation, IssueUnmergeOperation

logger = logging.getLogger(__name__)


def log_operation(
    operation: IssueMergeOperation | IssueUnmergeOperation,
    event: str,
    *,
    level: int = logging.INFO,
    **fields: object,
) -> None:
    fields.update(project_id=operation.project_id, operation_id=operation.id)
    fields.setdefault("destination_group_id", operation.destination_group_id)
    if task := current_task():
        fields["activation_id"] = task.id
    if isinstance(operation, IssueMergeOperation):
        fields["kind"] = "merge"
        fields["source_count"] = len(operation.source_group_ids)
        index = operation.batch_cursor.get("source_index")
        if index is not None and 0 <= index < len(operation.source_group_ids):
            fields.update(source_index=index, source_group_id=operation.source_group_ids[index])
    else:
        fields.update(kind="unmerge", source_group_id=operation.source_group_id)
    logger.log(level, event, extra=fields)
