from sentry.workflow_engine.types import ActionInvocation, UnsupportedActionEvent, WorkflowEventData


def require_issue_group(event_data: WorkflowEventData) -> None:
    if event_data.group is None:
        raise UnsupportedActionEvent("This action requires an issue group")


def require_project_scoped_detector(invocation: ActionInvocation) -> None:
    if invocation.detector.project_id is None:
        raise UnsupportedActionEvent("This action requires a project-scoped detector")
