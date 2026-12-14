from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Any, cast
from uuid import UUID

import jsonschema
from django.db import router, transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework import serializers

from sentry.api.exceptions import ConflictError
from sentry.api.helpers.creator import CreatorReference
from sentry.investigations.models import InvestigationOrchestrationRun
from sentry.investigations.services.action_kinds.connect_telemetry import TelemetrySuggestionFilter
from sentry.investigations.services.orchestration_events import complete_report_metadata
from sentry.models.organization import Organization
from sentry.notebooks.contracts import MAX_MARKDOWN_CHARS, ActionRequestItem
from sentry.notebooks.models import (
    Notebook,
    NotebookBlock,
    NotebookBlockExecution,
    NotebookBlockExecutionProject,
    NotebookBlockExecutionStatus,
    NotebookBlockExecutor,
    NotebookBlockKind,
    NotebookEvidenceProject,
    NotebookWorkflowRun,
    WorkflowEvidenceScope,
)
from sentry.notebooks.services.action_requests import sync_snapshot_action_requests
from sentry.notebooks.services.notebooks import (
    NotebookWriterConflict,
    _validate_project_ids,
    create_manual_notebook,
    has_default_notebook_title,
    latest_workflow_binding,
    lock_workflow_writer_node,
    require_workflow_writer,
    validate_evidence_scope,
    writer_provenance,
)
from sentry.notebooks.services.producer_sources import workflow_block_key
from sentry.notebooks.services.producer_writes import notebook_writes
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.utils import json


def open_workflow_notebook(
    organization: Organization,
    run_id: UUID,
    *,
    destination: Notebook | None,
    creator: CreatorReference,
    title: str,
    project_ids: list[int],
    generate_placeholder_title: bool = False,
    previous_run_id: UUID | None = None,
) -> Notebook:
    def destination_notebook() -> Notebook:
        return destination or create_manual_notebook(
            organization=organization,
            creator=creator,
            title=title,
            project_ids=project_ids,
            filters={},
        )

    # get_or_create evaluates callable defaults inside its savepoint. A simultaneous
    # first open that loses the unique-key race also rolls back its blank notebook.
    with transaction.atomic(using=router.db_for_write(Notebook)):
        latest = None
        if destination is not None:
            destination = Notebook.objects.select_for_update().get(
                pk=destination.pk, organization=organization
            )
            latest = latest_workflow_binding(destination)
            if (latest is None and previous_run_id is not None) or (
                latest is not None and latest.run_id not in (run_id, previous_run_id)
            ):
                raise NotebookWriterConflict("Another workflow owns this notebook.")
        elif previous_run_id is not None:
            raise serializers.ValidationError("A previous run requires a notebook destination.")
        binding, created = NotebookWorkflowRun.objects.get_or_create(
            organization=organization,
            run_id=run_id,
            defaults={"notebook": destination_notebook, "preserve_title": destination is not None},
        )
        if destination is not None and destination.id != binding.notebook_id:
            raise NotebookWriterConflict("This workflow already opened another notebook.")
        notebook = Notebook.objects.select_for_update().get(
            pk=binding.notebook_id, organization=organization
        )
        if not created and (latest or latest_workflow_binding(notebook)) != binding:
            raise NotebookWriterConflict("Another workflow owns this notebook.")
        if created and latest is not None:
            sync_snapshot_action_requests(notebook, [], workflow_run=latest)
            if not latest.preserve_title:
                binding.update(preserve_title=False)
        if notebook.status != "active":
            raise ConflictError("Archived notebooks are read-only.")
        # Only the launch that created the draft may replace its untouched placeholder,
        # even if the open is retried.
        if created and generate_placeholder_title and has_default_notebook_title(notebook):
            binding.update(preserve_title=False)
        evidence = _validate_project_ids(organization.id, project_ids)
        validate_evidence_scope(list(notebook.projects.values_list("id", flat=True)), evidence)
        if notebook.workflow_evidence_scope != WorkflowEvidenceScope.ORGANIZATION:
            scope = WorkflowEvidenceScope.ORGANIZATION
            if evidence:
                scope = WorkflowEvidenceScope.PROJECTS
                NotebookEvidenceProject.objects.bulk_create(
                    [
                        NotebookEvidenceProject(notebook=notebook, project_id=pid)
                        for pid in evidence
                    ],
                    ignore_conflicts=True,
                )
            if notebook.workflow_evidence_scope != scope:
                notebook.update(workflow_evidence_scope=scope)
        return notebook


def validate_embed(value: Any, widgets: list[dict[str, Any]]) -> None:
    if not isinstance(value, dict) or set(value) != {"name", "body"}:
        raise serializers.ValidationError({"embed": "Provide a widget name and body."})
    widget = next(
        (w for w in widgets if w["name"] == value["name"] and "block" in w["level"]), None
    )
    if widget is None or len(json.dumps(value)) > MAX_MARKDOWN_CHARS:
        raise serializers.ValidationError({"embed": "Unknown, unavailable, or oversized widget."})
    try:
        jsonschema.validate(value["body"], widget.get("body") or {})
    except jsonschema.ValidationError as error:
        path = ["embed", "body", *map(str, error.absolute_path)]
        reason = "Check the widget schema."
        keyword = error.absolute_schema_path[-1] if error.absolute_schema_path else None
        if keyword == "required" and isinstance(error.instance, dict):
            missing = next(key for key in error.validator_value if key not in error.instance)
            path.append(missing)
            reason = "This field is required."
        elif keyword == "type" and isinstance(error.validator_value, str):
            reason = f"Expected {error.validator_value}."
        raise serializers.ValidationError(
            {"embed": {"field": ".".join(path), "reason": reason}}
        ) from error


def link_writer_run(
    organization: Organization,
    run_id: UUID,
    seer_run_state_id: int | None = None,
    user_id: int | None = None,
    *,
    conversation_id: str | None = None,
    node_run_id: UUID | None = None,
    attempt: int | None = None,
) -> UUID:
    """Register the writer after the workflow has opened its notebook."""
    with transaction.atomic(using=router.db_for_write(NotebookWorkflowRun)):
        notebook_id = NotebookWorkflowRun.objects.values_list("notebook_id", flat=True).get(
            organization=organization, run_id=run_id
        )
        notebook = Notebook.objects.select_for_update().get(
            pk=notebook_id, organization=organization
        )
        binding = latest_workflow_binding(notebook)
        if binding is None or binding.run_id != run_id:
            raise NotebookWriterConflict("Another workflow owns this notebook.")
        if notebook.status != "active":
            raise NotebookWriterConflict("Archived notebooks are read-only.")
        node = lock_workflow_writer_node(notebook, run_id)
        defaults = {
            "user_id": user_id,
            "mirror_status": SeerRunMirrorStatus.LIVE,
            "last_triggered_at": timezone.now(),
            "referrer": "workflow.notebook",
        }
        if conversation_id is None:
            assert seer_run_state_id is not None
            previous = binding.writer_run
            if node is not None:
                if node.checkpoint.get("explorer_run_id") != seer_run_state_id:
                    raise NotebookWriterConflict("The Explorer run is not the current writer.")
            elif previous and (
                previous.harness_conversation_id is not None
                or (previous.seer_run_state_id or 0) > seer_run_state_id
            ):
                raise NotebookWriterConflict("A later writer has already opened this notebook.")
            writer, _ = SeerRun.objects.get_or_create(
                seer_run_state_id=seer_run_state_id,
                defaults={**defaults, "organization": organization, "type": SeerRunType.EXPLORER},
            )
            if writer.organization_id != organization.id or writer.type != SeerRunType.EXPLORER:
                raise NotebookWriterConflict("The writer run does not match this workflow.")
        else:
            if (
                node is None
                or node.uuid != node_run_id
                or node.checkpoint["attempt"] != attempt
                or node.checkpoint.get("conversation_id") != conversation_id
                or node.checkpoint["status"] not in ("running", "awaiting_input", "succeeded")
            ):
                raise NotebookWriterConflict("The conversation is not the current writer.")
            provenance = writer_provenance(run_id, node)
            writer, _ = SeerRun.objects.get_or_create(
                organization=organization,
                harness_conversation_id=conversation_id,
                defaults={
                    **defaults,
                    "type": SeerRunType.HARNESS_NOTEBOOK_WRITER,
                    "extras": {"notebook_writer": provenance},
                },
            )
            if (
                writer.type != SeerRunType.HARNESS_NOTEBOOK_WRITER
                or writer.extras.get("notebook_writer") != provenance
            ):
                raise NotebookWriterConflict("The conversation is already bound to another writer.")
        if binding.writer_run_id != writer.id:
            binding.update(writer_run_id=writer.id)
        return writer.uuid


def write_workflow_block(
    notebook: Notebook,
    *,
    workflow_run_id: UUID,
    writer_run_id: int | str,
    key: str,
    revision: int,
    kind: str,
    user_id: int | None,
    block_version: int | None = None,
    content: str = "",
    embed: dict[str, Any] | None = None,
    embed_source: str | None = None,
) -> tuple[NotebookBlock, bool]:
    with notebook_writes(notebook) as writes:
        binding = require_workflow_writer(notebook, workflow_run_id, writer_run_id)
        blocks = notebook.blocks
        stored_key = workflow_block_key(workflow_run_id, key)
        block = blocks.filter(producer_key=stored_key).order_by("-producer_revision").first()
        created = block is None
        if block is None:
            position = blocks.filter(deleted_at__isnull=True).aggregate(last=Max("position"))[
                "last"
            ]
            block = NotebookBlock(
                notebook=notebook,
                producer_key=stored_key,
                created_by_id=user_id,
                position=0 if position is None else position + 1,
            )
        elif (
            revision == block.producer_revision
            and block.deleted_at is None
            and (block.kind, block.content, block.embed, block.embed_source)
            == (kind, content, embed, embed_source)
        ):
            return block, False
        if revision != (block.producer_revision or 0) + 1:
            raise ConflictError("Read the block and use the next producer revision.")
        if block.deleted_at is not None:
            raise ConflictError("This block was removed. Use a new key to append a block.")
        if block_version != (None if created else block.version):
            raise ConflictError("Read the block before changing its contents.")
        block.kind = kind
        block.content = content
        block.generated_content = content
        block.embed = embed
        block.embed_source = embed_source
        block.embed_summary = None
        block.producer_revision = revision
        if isinstance(writer_run_id, str):
            block.producing_writer_run_id = binding.writer_run_id
            block.producing_seer_run_id = None
        else:
            block.producing_writer_run_id = None
            block.producing_seer_run_id = writer_run_id
        block.last_edited_by_id = user_id
        if not created:
            block.version += 1
        block.save()
        if kind == NotebookBlockKind.EMBED:
            # Each revision is evidence produced by the writer, even if a later edit replaces it.
            scope = writes.notebook.workflow_evidence_project_ids()
            snapshot = {
                "workflowRunId": str(workflow_run_id),
                "producerRevision": revision,
                "embedSource": embed_source,
                "projectIds": scope,
            }
            now = timezone.now()
            execution = NotebookBlockExecution.objects.create(
                block=block,
                block_version=block.version,
                executor=NotebookBlockExecutor.CODE_MODE,
                status=NotebookBlockExecutionStatus.COMPLETED,
                seer_run_id=binding.writer_run_id,
                triggered_by_id=user_id,
                input_snapshot=snapshot,
                input_fingerprint=hashlib.sha256(
                    json.dumps(snapshot, sort_keys=True).encode()
                ).hexdigest(),
                result={"embed": embed},
                started_at=now,
                completed_at=now,
            )
            NotebookBlockExecutionProject.objects.bulk_create(
                [
                    NotebookBlockExecutionProject(execution=execution, project_id=pid)
                    for pid in scope or []
                ]
            )
        writes.mark_changed()
        return block, created


def save_summary(
    binding: NotebookWorkflowRun,
    writer_run_id: int | str,
    block_id: int,
    version: int,
    finding: str,
) -> NotebookBlock:
    notebook = binding.notebook
    with notebook_writes(notebook) as writes:
        require_workflow_writer(notebook, binding.run_id, writer_run_id)
        block = notebook.blocks.filter(
            pk=block_id, deleted_at__isnull=True, kind=NotebookBlockKind.EMBED
        ).get_or_none()
        if block is None:
            raise ConflictError("The block has been removed or replaced.")
        # Keep the original multiline query separately. Its JSON representation fits on one line.
        source = block.embed_source or ""
        source_line = json.dumps(source) if "\n" in source or "\r" in source else source
        summary = f"{finding}\n{source_line}"
        if block.version == version + 1 and block.embed_summary == summary:
            return block
        if block.version != version:
            raise ConflictError("The block changed while its summary was being generated.")
        block.executions.filter(
            block_version=version, input_snapshot__has_key="producerRevision"
        ).update(result={"embed": block.embed, "summary": summary})
        block.update(embed_summary=summary, version=block.version + 1)
        writes.mark_changed()
        return block


def content_revision(notebook: Notebook) -> str:
    versions = (
        notebook.blocks.filter(deleted_at__isnull=True)
        .order_by("position", "id")
        .values_list("id", "version", "result_execution_id")
    )
    return block_revision(versions)


def block_revision(versions: Iterable[tuple[int, int, int | None]]) -> str:
    # Keep the existing revision for blocks without a published query result.
    rows = [
        (pk, version, result) if result is not None else (pk, version)
        for pk, version, result in versions
    ]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def deliver_finalizer(
    binding: NotebookWorkflowRun,
    writer_run_id: int | str,
    revision: str,
    section: str,
    result: dict[str, Any],
) -> None:
    # Verification may read the control silo. Check before taking the notebook lock.
    suggestions = []
    if section == "nextSteps":
        telemetry = TelemetrySuggestionFilter()
        suggestions = [
            item
            for item in result["suggestions"]
            if telemetry.should_show(binding.organization_id, item["action"])
        ]
        if (
            suggestions
            and any(item["primary"] for item in result["suggestions"])
            and not any(item["primary"] for item in suggestions)
        ):
            suggestions[0] = {**suggestions[0], "primary": True}

    with transaction.atomic(using=router.db_for_write(Notebook)):
        # Notebook edits and orchestration events acquire the notebook lock first.
        notebook = Notebook.objects.select_for_update().get(pk=binding.notebook_id)
        orchestration = (
            InvestigationOrchestrationRun.objects.select_for_update()
            .filter(investigation_id=binding.notebook_id)
            .get_or_none()
        )
        binding = require_workflow_writer(notebook, binding.run_id, writer_run_id)
        if notebook.status != "active" or content_revision(notebook) != revision:
            raise ConflictError(
                {
                    "code": "notebook_revision_changed",
                    "detail": "Notebook contents changed after authoring.",
                }
            )
        if binding.delivered.get(section) == revision:
            return
        blocks = notebook.blocks.filter(deleted_at__isnull=True)
        if not blocks.exists():
            raise ConflictError("The notebook is empty.")
        if blocks.filter(kind=NotebookBlockKind.EMBED, embed_summary__isnull=True).exists():
            raise ConflictError("A rich block is awaiting its summary.")
        if section == "metadata" and orchestration:
            orchestration.investigation = notebook
            complete_report_metadata(
                orchestration,
                {
                    "title": None if binding.preserve_title else result["title"],
                    "summary": result["summary"],
                    "summaryDescription": result["description"],
                },
            )
            orchestration.save(update_fields=["projection", "notebook_revision", "date_updated"])
        elif section == "metadata":
            notebook.update(
                title=notebook.title if binding.preserve_title else result["title"],
                summary=result["summary"],
                summary_description=result["description"],
                version=notebook.version + 1,
            )
        else:
            actions = [
                cast(ActionRequestItem, {**item, "reportRevision": notebook.version})
                for item in suggestions
            ]
            sync_snapshot_action_requests(notebook, actions, workflow_run=binding)
            notebook.update(version=notebook.version + 1)
        binding.update(delivered={**binding.delivered, section: revision})
