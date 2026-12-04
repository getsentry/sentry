from typing import Any
from uuid import uuid4

from django.db import router, transaction
from django.utils import timezone
from rest_framework.response import Response

from sentry.investigations.services.breached_metrics import BreachedMetricSource
from sentry.investigations.services.orchestration import (
    create_agentic_breached_metric_investigation,
)
from sentry.investigations.services.workflow_client import forward_workflow_request
from sentry.investigations.services.workflow_runtime import (
    public_workflow_launch,
    workflow_launch_request_id,
)
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook
from sentry.viewer_context import ActorId


def claim_workflow_launch(notebook: Notebook) -> dict[str, str] | None:
    """The caller holds the notebook row lock until the launch attempt commits."""
    launch = public_workflow_launch(notebook)
    if (launch and launch["status"] == "starting") or notebook.notebookworkflowrun_set.exists():
        return None
    attempt = {
        "attempt": str(uuid4()),
        "requestId": str(workflow_launch_request_id(notebook.id)),
        "startedAt": timezone.now().isoformat(),
        "status": "starting",
    }
    notebook.update(workflow_launch=attempt)
    return attempt


def submit_workflow_launch(
    notebook: Notebook, attempt: dict[str, str], workflow_input: dict[str, Any]
) -> Response:
    return forward_workflow_request(
        "POST",
        "/runs",
        operation="runs",
        data={
            "workflow": "breached_metrics",
            "requestId": attempt["requestId"],
            "input": {**workflow_input, "notebookId": str(notebook.id)},
        },
    )


def record_launch_response(
    notebook: Notebook, attempt: dict[str, str], *, error: str | None
) -> bool:
    # Binding the run clears the attempt. A late response must not overwrite a binding or retry.
    return bool(
        Notebook.objects.filter(pk=notebook.pk, workflow_launch=attempt).update(
            workflow_launch={
                **attempt,
                "status": "failed" if error else "unconfirmed",
                "detail": error[:1000] if error else "Waiting for Seer to confirm the start.",
            }
        )
    )


def launch_rejection(response: Response) -> str | None:
    if 400 <= response.status_code < 500 and response.status_code not in (408, 429):
        detail = response.data.get("detail") if isinstance(response.data, dict) else None
        return str(detail or "Seer rejected the investigation.")
    return None


def start_metric_workflow(
    *, organization: Organization, creator: ActorId, resolved_source: BreachedMetricSource
) -> tuple[Notebook, bool]:
    from sentry.tasks.seer.investigation import dispatch_metric_workflow

    database = router.db_for_write(Notebook)
    notebook, created = create_agentic_breached_metric_investigation(
        organization=organization,
        creator=creator,
        resolved_source=resolved_source,
        title=None,
        project_ids=[resolved_source.project_id],
        filters={},
        use_workflow=True,
    )
    with transaction.atomic(using=database):
        notebook = Notebook.objects.select_for_update().get(pk=notebook.pk)
        attempt = claim_workflow_launch(notebook)
        if attempt is not None:
            transaction.on_commit(
                lambda: dispatch_metric_workflow.delay(notebook.id, attempt["attempt"]),
                using=database,
            )
    return notebook, created
