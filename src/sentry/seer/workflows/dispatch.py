from __future__ import annotations

import logging
from datetime import timedelta
from functools import partial
from typing import Any
from uuid import UUID, uuid4

from django.contrib.auth.models import AnonymousUser
from django.db import router, transaction
from django.utils import timezone

from sentry import search
from sentry.api.client import client
from sentry.api.event_search import SearchFilter
from sentry.api.helpers.group_index.index import parse_and_convert_issue_search_query
from sentry.auth.access import ServiceAccountAccess, from_service_account_auth
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.models.workflow import (
    SeerWorkflowExecutionExtras,
    SeerWorkflowRunExecution,
    SeerWorkflowRunExtras,
    WorkflowRunError,
)
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.service_accounts.auth import resolve_service_account
from sentry.snuba.referrer import Referrer
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

logger = logging.getLogger(__name__)


def dispatch_investigation(run: SeerWorkflowRunLifecycle) -> None:
    """Start one investigation after the execution commits. Its terminal checkpoint completes it."""
    (execution,) = run.create_executions([SeerWorkflowExecutionExtras()])
    execution = run.start_execution(execution.id)
    transaction.on_commit(
        partial(_start_investigation, run, execution, uuid4()),
        using=router.db_for_write(SeerWorkflowRunExecution),
    )


def _start_investigation(
    run: SeerWorkflowRunLifecycle, execution: SeerWorkflowRunExecution, request_id: UUID
) -> None:
    """Ask Seer to start the workflow and link its notebook as the execution's output.

    The finished workflow run finds the execution through that link. The execution fails if
    the request is refused or the run has no notebook.
    """
    log_extra: dict[str, Any] = {
        "organization_id": run.organization_id,
        "run_id": run.run_id,
        "execution_id": execution.id,
        "request_id": str(request_id),
    }
    try:
        # The workflow runs as the automation's service account, which also owns the workflow run.
        workflow_run = run.get_run()
        config = workflow_run.workflow_config
        service_account = (
            resolve_service_account(config.service_account_id, run.organization_id)
            if config is not None and config.service_account_id is not None
            else None
        )
        if service_account is None:
            logger.warning("seer.automation.investigation.no_service_account", extra=log_extra)
            run.complete_execution(
                execution.id,
                error=WorkflowRunError(
                    code="service_account_unavailable",
                    message="The automation has no service account.",
                ),
            )
            return

        principal, credential = service_account
        snapshot = SeerWorkflowRunExtras.parse_obj(workflow_run.extras).snapshot
        access = from_service_account_auth(credential, run.organization_id)
        if not isinstance(
            access, ServiceAccountAccess
        ) or not access.accessible_project_ids.issuperset(snapshot.project_ids):
            run.complete_execution(
                execution.id,
                error=WorkflowRunError(
                    code="project_access_denied",
                    message="The service account cannot access all projects in this run.",
                ),
            )
            return

        if "prompt" in snapshot.action_settings:
            workflow = "automation_prompt"
            inputs: dict[str, Any] = {"prompt": snapshot.action_settings["prompt"]}
        else:
            # Skills and legacy automations still run Autofix on the top issue.
            workflow = "autofix"
            projects = list(
                Project.objects.filter(
                    organization_id=run.organization_id,
                    status=ObjectStatus.ACTIVE,
                    id__in=snapshot.project_ids,
                ).order_by("id")
            )
            issue = top_issue_by_volume(run.organization_id, projects)
            if issue is None:
                logger.info("seer.automation.investigation.no_issue", extra=log_extra)
                run.complete_execution(
                    execution.id,
                    error=WorkflowRunError(
                        code="no_issue",
                        message="Cancelled - No unresolved issue had events in the last 6 hours.",
                    ),
                )
                return
            inputs = issue

        # Sign the request as the service account regardless of who triggered the run.
        viewer_context = ViewerContext(
            organization_id=run.organization_id,
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=principal.service_account_id),
        )
        with viewer_context_scope(viewer_context):
            # TODO: make this request in an outbox handler after notebook/output commit, using a util rather than api client
            response = client.post(
                path=f"/organizations/{run.organization_id}/investigation-workflows/runs/",
                data={"workflow": workflow, "requestId": str(request_id), "input": inputs},
                user=principal,
                auth=credential,
            )
        log_extra["workflow_run_id"] = response.data.get("id")
        notebook_id = response.data.get("notebookId")
        if notebook_id is None:
            logger.warning("seer.automation.investigation.no_notebook", extra=log_extra)
            run.complete_execution(
                execution.id,
                error=WorkflowRunError(
                    code="output_unavailable", message="Failed to link notebook output"
                ),
            )
            return
        SeerWorkflowOutputLink.objects.get_or_create(
            execution_id=execution.id, notebook_id=int(notebook_id)
        )
        logger.info(
            "seer.automation.investigation.started",
            extra={**log_extra, "notebook_id": notebook_id},
        )
    except Exception:
        logger.exception("seer.automation.investigation.failed", extra=log_extra)
        run.complete_execution(
            execution.id,
            error=WorkflowRunError(
                code="dispatch_failed", message="Could not start the investigation workflow."
            ),
        )


def top_issue_by_volume(organization_id: int, projects: list[Project]) -> dict[str, Any] | None:
    """The unresolved issue with the most events in the last 6 hours in `projects`."""
    if not projects:
        return None
    organization = Organization.objects.get_from_cache(id=organization_id)
    search_filters = parse_and_convert_issue_search_query(
        "is:unresolved", organization, projects, [], AnonymousUser()
    )
    now = timezone.now()
    groups = list(
        search.backend.query(
            projects=projects,
            date_from=now - timedelta(hours=6),
            date_to=now,
            search_filters=[f for f in search_filters if isinstance(f, SearchFilter)],
            sort_by="freq",
            limit=1,
            referrer=Referrer.SEER_SCHEDULED_AUTOMATION_TOP_ISSUE,
        )
    )
    if not groups:
        return None
    (group,) = groups
    return {
        "group_id": group.id,
        "short_id": group.qualified_short_id,
        "title": group.title,
        "culprit": group.culprit or None,
        "project_id": group.project_id,
    }
