from typing import Any

from rest_framework.exceptions import PermissionDenied

from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.serializers import serialize
from sentry.auth.access import Access
from sentry.investigations.services.workflow_report import notebook_report
from sentry.models.organization import Organization
from sentry.notebooks.access import NOTEBOOK_SCOPES, has_notebooks_access
from sentry.notebooks.endpoints.serializers.block import (
    NotebookBlockSerializer,
    NotebookBlockSerializerResponse,
)
from sentry.notebooks.models import Notebook, NotebookBlock, NotebookWorkflowRun
from sentry.notebooks.models.notebook import NotebookProject, WorkflowEvidenceScope
from sentry.seer.agent.client_utils import render_context_node
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser

_BLOCK_OUTPUT_MAX_CHARS = 4_000
_ACTIVE_BLOCK_STATUSES = frozenset({"pending", "running", "awaiting_input", "stopping"})


def get_investigation_chat_notebook(
    *,
    organization: Organization,
    notebook_id: int,
    user: User | RpcUser,
    access: Access,
) -> Notebook:
    if not has_notebooks_access(organization, actor=user):
        raise ResourceDoesNotExist
    if not any(access.has_scope(scope) for scope in NOTEBOOK_SCOPES):
        raise PermissionDenied
    notebook = Notebook.objects.get_or_none(organization_id=organization.id, id=notebook_id)
    if notebook is None:
        raise ResourceDoesNotExist
    return notebook


def _block_output(block: NotebookBlockSerializerResponse) -> str | None:
    if block["kind"] == "embed":
        if block["embed"] or block["embedSummary"] or block["embedSource"]:
            return block["embedSummary"] or block["embedSource"] or block["content"]
        return None

    output = block["output"]
    result = output if isinstance(output, dict) else {}
    execution = block["currentExecution"]
    working = block["outputStatus"] in _ACTIVE_BLOCK_STATUSES or (
        execution is not None and execution["status"] in _ACTIVE_BLOCK_STATUSES
    )
    if block["kind"] == "text":
        markdown = result.get("markdown")
        text = markdown if isinstance(markdown, str) else block["content"]
        return text if text.strip() or (working and block["title"].strip()) else None

    table = result.get("tableMarkdown")
    view = result.get("preferredView")
    if (
        isinstance(table, str)
        and view in ("table", "chart")
        and result.get("isEmpty") is not True
        and (table.strip() or (view == "chart" and isinstance(result.get("chart"), dict)))
    ):
        return table
    if working and block["title"].strip():
        return table if isinstance(table, str) else block["content"]
    return None


def _hypothesis_context(hypothesis: dict[str, Any], primary_id: str | None) -> dict[str, Any]:
    verdict = hypothesis.get("agentVerdict")
    return {
        "id": hypothesis["id"],
        "number": hypothesis["order"] + 1,
        "statement": hypothesis["statement"],
        "rationale": hypothesis.get("rationale"),
        "status": hypothesis["effectiveStatus"],
        "confidence": hypothesis.get("confidence"),
        "isConclusion": hypothesis["id"] == primary_id,
        "verdict": {key: verdict.get(key) for key in ("verdict", "rationale", "remainingGaps")}
        if verdict
        else None,
        "verificationSteps": [
            {key: step.get(key) for key in ("title", "objective", "status", "result")}
            for step in hypothesis.get("verificationSteps", [])
        ],
        "evidence": [
            {key: item.get(key) for key in ("kind", "title", "summary", "url")}
            for item in hypothesis["evidence"]
        ],
    }


def build_completed_investigation_context(
    notebook: Notebook, *, user: User | RpcUser
) -> str | None:
    """Render the saved findings of an authorized, completed investigation for Seer chat."""
    if notebook.workflow_evidence_scope == WorkflowEvidenceScope.NONE:
        return None
    report = notebook_report(notebook)
    if report is None or report["status"] != "succeeded":
        return None

    children = [
        {
            "nodeType": "investigation-hypothesis",
            "data": _hypothesis_context(hypothesis, report.get("primaryHypothesisId")),
        }
        for hypothesis in report["hypotheses"]
    ]
    hypothesis_block_keys = set(report["hypothesisBlockKeys"])
    blocks = list(
        NotebookBlock.objects.filter(notebook=notebook, deleted_at__isnull=True).order_by(
            "position", "id"
        )
    )
    for block in serialize(blocks, user, NotebookBlockSerializer()):
        if block["version"] == 1 and block["producerKey"] in hypothesis_block_keys:
            continue
        output = _block_output(block)
        if output is None:
            continue
        output = output.strip()
        children.append(
            {
                "nodeType": "investigation-block",
                "data": {
                    "id": block["id"],
                    "version": block["version"],
                    "position": block["position"],
                    "title": block["title"],
                    "kind": block["kind"],
                    "output": output[:_BLOCK_OUTPUT_MAX_CHARS] or None,
                    "outputTruncated": len(output) > _BLOCK_OUTPUT_MAX_CHARS,
                    "request": block["generationPrompt"] or None,
                },
            }
        )

    project_ids = list(
        NotebookProject.objects.filter(notebook=notebook)
        .order_by("project_id")
        .values_list("project_id", flat=True)
    )

    # A recheck can change the current binding and notebook while we read the report.
    current_run_id = (
        NotebookWorkflowRun.objects.filter(notebook=notebook)
        .order_by("-id")
        .values_list("run_id", flat=True)
        .first()
    )
    if (
        str(current_run_id) != report["runId"]
        or not Notebook.objects.filter(id=notebook.id, version=notebook.version).exists()
    ):
        return None

    return render_context_node(
        {
            "nodeType": "investigation",
            "data": {
                "id": str(notebook.id),
                "title": notebook.title,
                "version": notebook.version,
                "url": notebook.get_absolute_url(),
                "status": notebook.status,
                "projectIds": project_ids,
                "sourceType": notebook.source_type,
                "sourceRef": notebook.source.get("ref"),
                "summary": notebook.summary,
                "summaryDescription": notebook.summary_description,
                "runId": report["runId"],
                "runStatus": report["status"],
                "runPhase": report["phase"],
            },
            "children": children,
        },
        depth=0,
    )
