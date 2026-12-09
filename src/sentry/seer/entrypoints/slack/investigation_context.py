from __future__ import annotations

from typing import TYPE_CHECKING

from sentry.api.serializers import serialize
from sentry.investigations.services.workflow_report import notebook_report
from sentry.notebooks.endpoints.serializers.block import (
    NotebookBlockSerializer,
    NotebookBlockSerializerResponse,
)
from sentry.notebooks.models import NotebookBlock, NotebookBlockKind, NotebookWorkflowRun
from sentry.notebooks.models.notebook import WorkflowEvidenceScope

if TYPE_CHECKING:
    from sentry.notebooks.models import Notebook
    from sentry.users.services.user.model import RpcUser


# Match the investigation page's per-block excerpt limit and leave room for Slack history.
_BLOCK_EXCERPT_CHARS = 4_000
_FINDINGS_CONTEXT_CHARS = 16_000


def _block_excerpt(block: NotebookBlockSerializerResponse) -> str:
    if block["kind"] == NotebookBlockKind.EMBED:
        return block["embedSummary"] or block["embedSource"] or block["content"]

    is_text = block["kind"] == NotebookBlockKind.TEXT
    output = block["output"]
    if isinstance(output, dict):
        result = output.get("markdown" if is_text else "tableMarkdown")
        if isinstance(result, str):
            return result
    return block["content"] if is_text else ""


def build_completed_investigation_findings(investigation: Notebook, user: RpcUser) -> str:
    """Render saved findings for an investigation the sender can read."""
    if investigation.workflow_evidence_scope == WorkflowEvidenceScope.NONE:
        return ""
    report = notebook_report(investigation, viewer_id=user.id)
    if report is None or report["status"] != "succeeded":
        return ""

    lines: list[str] = []
    primary_id = report.get("primaryHypothesisId")
    hypotheses = sorted(report["hypotheses"], key=lambda hypothesis: hypothesis["id"] != primary_id)
    for hypothesis in hypotheses:
        heading = "Conclusion" if hypothesis["id"] == primary_id else "Hypothesis"
        lines.append(f"### {heading}: {hypothesis['statement']}")
        lines.append(f"Status: {hypothesis['effectiveStatus']}")
        if rationale := hypothesis.get("rationale"):
            lines.append(f"Hypothesis rationale: {rationale}")
        if verdict := hypothesis.get("agentVerdict"):
            lines.append(f"Verdict: {verdict['verdict']}")
            lines.append(f"Verdict rationale: {verdict['rationale']}")
        for evidence in hypothesis["evidence"]:
            lines.append(f"- Evidence: {evidence['title']}")
            if summary := evidence.get("summary"):
                lines.append(f"  {summary}")
            if url := evidence.get("url"):
                lines.append(f"  {url}")

    blocks = list(
        NotebookBlock.objects.filter(notebook=investigation, deleted_at__isnull=True).order_by(
            "position", "id"
        )
    )
    hypothesis_block_keys = set(report["hypothesisBlockKeys"])
    for block in serialize(blocks, user, NotebookBlockSerializer()):
        if block["version"] == 1 and block["producerKey"] in hypothesis_block_keys:
            continue
        excerpt = _block_excerpt(block).strip()
        if excerpt:
            title = block["title"] or f"Block {block['position'] + 1}"
            lines.append(f"### Saved block: {title}")
            lines.append(excerpt[:_BLOCK_EXCERPT_CHARS])
            if len(excerpt) > _BLOCK_EXCERPT_CHARS:
                lines.append(
                    "[Block excerpt truncated. See the investigation for the full result.]"
                )

    # A recheck can change the current run while the report and blocks are being read.
    current_run_id = (
        NotebookWorkflowRun.objects.filter(notebook=investigation)
        .order_by("-id")
        .values_list("run_id", flat=True)
        .first()
    )
    if str(current_run_id) != report["runId"] or not lines:
        return ""

    context = "\n".join(["## Saved investigation findings", *lines])
    if len(context) > _FINDINGS_CONTEXT_CHARS:
        notice = "\n[Findings truncated. See the investigation for the full report.]"
        return context[: _FINDINGS_CONTEXT_CHARS - len(notice)].rstrip() + notice
    return context
