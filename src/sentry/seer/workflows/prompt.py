from __future__ import annotations

import logging
from collections.abc import Mapping
from uuid import UUID

from rest_framework.exceptions import PermissionDenied

from sentry.investigations.services.actor_access import resolve_investigation_service_account
from sentry.investigations.services.workflow_client import start_workflow_run
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook, NotebookSourceType
from sentry.notebooks.services.notebooks import create_notebook, get_or_create_source_notebook
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.viewer_context import Actor, ViewerContext, viewer_context_scope

logger = logging.getLogger(__name__)

AUTOMATION_PROMPT_WORKFLOW = "automation_prompt"
AUTOMATION_AUTONOMOUS_WORKFLOW = "automation_autonomous"
# Seer rejects longer prompts.
MAX_PROMPT_LENGTH = 4096


def create_automation_investigation(
    *,
    organization: Organization,
    service_account_id: int,
    automation_id: int,
    request_id: UUID,
    title: str,
    project_ids: list[int],
) -> Notebook:
    """A repeated `request_id` returns the same notebook."""
    resolve_investigation_service_account(
        organization=organization, account_id=service_account_id, project_ids=project_ids
    )
    source_key = request_id.hex
    notebook, _ = get_or_create_source_notebook(
        organization=organization,
        source_key=source_key,
        create=lambda revision: create_notebook(
            organization=organization,
            created_by_id=None,
            created_by_service_account_id=service_account_id,
            title=title,
            source_type=NotebookSourceType.AUTOMATION,
            source_key=source_key,
            source={
                "type": NotebookSourceType.AUTOMATION,
                "ref": {"automationId": str(automation_id)},
            },
            source_revision=revision,
            filters={},
            project_ids=project_ids,
        ),
    )
    return notebook


def start_automation_prompt_workflow(
    *,
    notebook: Notebook,
    prompt: str,
    request_id: UUID,
    report_schema: Mapping[str, object] | None = None,
) -> bool:
    """Returns False when Seer rejects the run. Raises SeerApiError when a retry could succeed."""
    creator = notebook.creator_actor
    if creator is None:
        raise PermissionDenied
    with viewer_context_scope(
        ViewerContext(
            organization_id=notebook.organization_id,
            actor=Actor(type=creator.type, actor_id=creator.id),
        )
    ):
        response = start_workflow_run(
            {
                "workflow": AUTOMATION_AUTONOMOUS_WORKFLOW
                if report_schema is not None
                else AUTOMATION_PROMPT_WORKFLOW,
                "requestId": str(request_id),
                "input": {
                    **(report_schema or {}),
                    "prompt": prompt,
                    "notebookId": str(notebook.id),
                    # Sorted so a retry sends Seer the same input.
                    "projectIds": sorted(notebook.projects.values_list("id", flat=True)),
                },
            }
        )
    if response.status_code >= 500 or response.status_code in (408, 429):
        raise SeerApiError("Seer could not start the automation prompt.", response.status_code)
    if response.status_code >= 400:
        logger.warning(
            "scheduled_automation.prompt.rejected",
            extra={
                "notebook_id": notebook.id,
                "status": response.status_code,
                "detail": str(response.data)[:1000],
            },
        )
        return False
    return True
