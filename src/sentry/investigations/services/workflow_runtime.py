"""Sentry owns the checkpoint. Workers evaluate the graph against a versioned snapshot."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from django.db import router, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied

from sentry.investigations.models import WorkflowNodeRun, WorkflowRun, WorkflowRunEvent
from sentry.investigations.services.actor_access import actor_can_investigate
from sentry.investigations.services.anomaly import (
    WorkflowAnomaly,
    get_or_create_anomaly_notebook,
    workflow_anomaly,
)
from sentry.investigations.services.breached_metrics import resolve_investigation_source
from sentry.investigations.services.highlight_query import anomaly_highlight
from sentry.investigations.services.orchestration import (
    get_or_create_metric_workflow_notebook,
)
from sentry.investigations.services.workflow_activity import (
    ConversationIdField,
    activity_snapshots,
    harness_activity_key,
)
from sentry.investigations.tasks import enqueue_work_object_update, enqueue_workflow_run_events
from sentry.investigations.types import ANOMALY_INVESTIGATION_WORKFLOW
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook, NotebookSourceType, NotebookWorkflowRun
from sentry.notebooks.services import NotebookSourceNotFound, NotebookValidationError
from sentry.notebooks.services.workflow import open_workflow_notebook
from sentry.seer.entrypoints.operator import process_investigation_updates
from sentry.seer_workflow_outputs.tasks import finish_investigation_executions
from sentry.viewer_context import ActorId, ActorType

logger = logging.getLogger(__name__)

PAUSED_RECOVERY_INTERVAL = timedelta(hours=1)
RECOVERY_CLAIM_TTL = timedelta(minutes=1)
# The Seer recovery endpoint accepts at most 100 UUIDs per request.
RECOVERY_BATCH_SIZE = 100


def public_workflow_launch(notebook: Notebook) -> dict[str, str] | None:
    attempt = notebook.workflow_launch
    if not attempt:
        return None
    status = attempt["status"]
    if status == "starting" and timezone.now() - datetime.fromisoformat(
        attempt["startedAt"]
    ) >= timedelta(seconds=30):
        # The request may have died between committing the draft and contacting Seer.
        status = "unconfirmed"
    return {"status": status, "detail": attempt.get("detail", "")}


def workflow_launch_request_id(notebook_id: int) -> UUID:
    """Keep the original UUID namespace so existing monitor launches can be retried."""
    return uuid5(NAMESPACE_URL, f"sentry:metric-investigation-v2:{notebook_id}")


def claim_workflow_launch(notebook: Notebook, *, background: bool = False) -> dict[str, str] | None:
    """Under the notebook lock, reserve a foreground request or enqueue it for the owner."""
    from sentry.tasks.seer.investigation import dispatch_metric_workflow

    if notebook.notebookworkflowrun_set.exists():
        return None
    previous = notebook.workflow_launch or {}
    launch = public_workflow_launch(notebook)
    if (
        launch
        and launch["status"] == "starting"
        and (not background or previous.get("delivery") == "task")
    ):
        return None
    attempt = {
        "attempt": str(uuid4()),
        "requestId": str(workflow_launch_request_id(notebook.id)),
        "startedAt": timezone.now().isoformat(),
        "status": "starting",
    }
    # Once an automation or Slack owns delivery, UI retries must go through the same worker.
    if background or previous.get("delivery") == "task":
        attempt["delivery"] = "task"
    notebook.update(workflow_launch=attempt)
    if attempt.get("delivery") == "task":

        def enqueue() -> None:
            try:
                dispatch_metric_workflow.delay(notebook.id, attempt["attempt"])
            except Exception:
                fail_metric_workflow_launch(
                    notebook.id, attempt, "Unable to queue the investigation."
                )
                raise

        transaction.on_commit(enqueue, using=router.db_for_write(Notebook))
        return None
    return attempt


def fail_metric_workflow_launch(notebook_id: int, attempt: dict[str, str], detail: str) -> None:
    from sentry.seer.entrypoints.operator import process_investigation_updates
    from sentry.seer_workflow_outputs.tasks import finish_investigation_executions

    if Notebook.objects.filter(pk=notebook_id, workflow_launch=attempt).update(
        workflow_launch={**attempt, "status": "failed", "detail": detail}
    ):
        # The broker itself may be down. Settle linked automations before scheduling Slack.
        finish_investigation_executions(investigation_id=notebook_id)
        process_investigation_updates.delay(investigation_id=notebook_id)


class StaleWorkflow(APIException):
    status_code = 409
    default_detail = "Workflow state changed."


class NodeCheckpoint(serializers.Serializer):
    id = serializers.UUIDField()
    node_id = serializers.CharField(max_length=128)
    status = serializers.ChoiceField(
        choices=(
            "pending",
            "ready",
            "running",
            "awaiting_input",
            "succeeded",
            "failed",
            "cancelled",
        )
    )
    workflow_run_id = serializers.UUIDField()
    organization_id = serializers.IntegerField(min_value=1)
    item_index = serializers.IntegerField(min_value=0, allow_null=True)
    explorer_run_id = serializers.IntegerField(min_value=1, allow_null=True)
    conversation_id = ConversationIdField(required=False, allow_null=True)
    state = serializers.DictField()
    attempt = serializers.IntegerField(min_value=0)
    next_check_at = serializers.DateTimeField(allow_null=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs.get("conversation_id") is not None and (
            attrs["explorer_run_id"] is not None or attrs["attempt"] == 0
        ):
            raise serializers.ValidationError(
                "A conversation ID requires a positive attempt and a null Explorer run ID."
            )
        return attrs


_NODE_EVENT_FIELDS = (
    "node_id",
    "item_index",
    "status",
    "attempt",
    "created_at",
    "updated_at",
    "next_check_at",
    "attempt_started_at",
)


def _node_event_payload(
    run: WorkflowRun, node: WorkflowNodeRun, value: dict[str, Any]
) -> dict[str, Any]:
    return {
        "id": str(node.uuid),
        "organization_id": run.organization_id,
        "workflow_id": run.checkpoint.get("workflow_id"),
        "workflow_run_id": str(run.uuid),
        **{key: value.get(key) for key in _NODE_EVENT_FIELDS},
    }


def _bind_harness_attempt(
    node: WorkflowNodeRun, checkpoint: dict[str, Any], attempt: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    key = harness_activity_key(attempt)
    binding = node.activity.get(key)
    conversation_id = checkpoint.get("conversation_id")
    if binding is not None:
        if checkpoint["explorer_run_id"] is not None or conversation_id not in (
            None,
            binding["conversation_id"],
        ):
            raise serializers.ValidationError("The node attempt already has a conversation.")
        if "conversation_id" not in checkpoint:
            checkpoint = {
                **checkpoint,
                "attempt": attempt,
                "conversation_id": binding["conversation_id"],
            }
        return checkpoint, node.activity
    if conversation_id is None:
        return checkpoint, node.activity
    if (
        node.checkpoint["attempt"] == attempt and node.checkpoint["explorer_run_id"] is not None
    ) or any(entry.get("conversation_id") == conversation_id for entry in node.activity.values()):
        raise serializers.ValidationError("The conversation conflicts with the node attempt.")
    return checkpoint, {**node.activity, key: {"conversation_id": conversation_id}}


def save_nodes(
    run: WorkflowRun, values: list[dict[str, Any]], *, event_version: int | None = None
) -> list[WorkflowRunEvent]:
    events = []
    for value in values:
        node = NodeCheckpoint(data=value)
        node.is_valid(raise_exception=True)
        if (
            value["workflow_run_id"] != str(run.uuid)
            or value["organization_id"] != run.organization_id
        ):
            raise serializers.ValidationError("Wrong workflow for node.")
        attempt = node.validated_data["attempt"]
        if value.get("conversation_id") is not None:
            value = {**value, "attempt": attempt}
        due = node.validated_data["next_check_at"]
        if value["status"] == "awaiting_input" and due is None and not value["state"].get("error"):
            due = timezone.now() + PAUSED_RECOVERY_INTERVAL
        if due and value.get("lease_expires_at"):
            due = max(due, serializers.DateTimeField().to_internal_value(value["lease_expires_at"]))
        saved, created = WorkflowNodeRun.objects.select_for_update().get_or_create(
            run=run,
            uuid=node.validated_data["id"],
            defaults={"checkpoint": value, "next_check_at": due},
        )
        value, activity = _bind_harness_attempt(saved, value, attempt)
        activity_changed = activity != saved.activity
        saved.activity = activity
        if not created:
            if event_version is not None and saved.checkpoint["status"] != value["status"]:
                events.append(
                    WorkflowRunEvent(
                        run=run,
                        version=event_version,
                        kind=WorkflowRunEvent.Kind.NODE_STATUS_CHANGED,
                        payload=_node_event_payload(run, saved, value),
                    )
                )
            saved.checkpoint = value
            saved.next_check_at = due
            fields = ["checkpoint", "next_check_at", "date_updated"]
            if activity_changed:
                fields.append("activity")
            saved.save(update_fields=fields)
        elif activity_changed:
            saved.save(update_fields=("activity",))
    return events


def _breach_source(
    definition: dict[str, Any],
    workflow_input: dict[str, Any],
    destination: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Read the breach identity from Seer's normalized input when the caller chose no notebook."""
    if (
        definition["name"] != "breached_metrics"
        or workflow_input.get("type") == "manual"
        or not definition.get("notebook")
        or destination is None
        or destination.get("notebookId") is not None
    ):
        return None
    seed = workflow_input.get("seed", {})
    if not isinstance(seed, dict):
        return None
    source = seed.get("sentrySource")
    if source is None:
        if seed.get("openPeriodId") is None or seed.get("metricIssueId") is None:
            return None
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": seed["metricIssueId"], "openPeriodId": seed["openPeriodId"]},
        }
    if not isinstance(source, dict):
        raise serializers.ValidationError({"source": "Expected a metric open period."})
    return source


def _anomaly_source(
    definition: dict[str, Any],
    workflow_input: dict[str, Any],
    destination: dict[str, Any] | None,
) -> WorkflowAnomaly | None:
    """Read the anomaly from Seer's normalized input when the caller chose no notebook."""
    if (
        not definition.get("notebook")
        or destination is None
        or destination.get("notebookId") is not None
    ):
        return None
    try:
        return workflow_anomaly(workflow_input)
    except NotebookValidationError as exc:
        raise serializers.ValidationError(exc.errors) from exc


def _breach_notebook(
    organization: Organization,
    source: dict[str, Any],
    detector_id: int,
    project_ids: list[int],
    creator: ActorId,
) -> tuple[Notebook, bool]:
    resolved = resolve_investigation_source(
        organization=organization, source=source, accessible_project_ids=set(project_ids)
    )
    if str(detector_id) != resolved.source["snapshot"]["monitor"]["id"]:
        raise NotebookValidationError({"source": "The open period belongs to a different monitor."})
    return get_or_create_metric_workflow_notebook(
        organization=organization,
        creator=creator,
        title=None,
        resolved_source=resolved,
        # As on the monitor page, leave the selection open for related evidence.
        project_ids=[],
        filters={},
    )


def run_owner(actor: ActorId) -> dict[str, int | None]:
    """The owner columns of a run started by a user or a service account."""
    if actor.type == ActorType.SERVICE_ACCOUNT:
        return {"user_id": None, "service_account_id": actor.id}
    if actor.type == ActorType.USER:
        return {"user_id": actor.id, "service_account_id": None}
    raise PermissionDenied


def create_run(
    organization: Organization,
    checkpoint: dict[str, Any],
    definition: dict[str, Any],
    nodes: list[dict[str, Any]],
    destination: dict[str, Any] | None,
) -> tuple[WorkflowRun, bool]:
    identity = checkpoint["execution_identity"]
    if (
        identity["organization_id"] != organization.id
        or checkpoint["organization_id"] != organization.id
        or identity["actor_type"] not in (ActorType.USER, ActorType.SERVICE_ACCOUNT)
        or type(identity["actor_id"]) is not int
        or identity["actor_id"] <= 0
    ):
        raise serializers.ValidationError("Invalid workflow owner.")
    source = _breach_source(definition, checkpoint["input"], destination)
    anomaly = _anomaly_source(definition, checkpoint["input"], destination)
    creator = ActorId(ActorType(identity["actor_type"]), identity["actor_id"])
    owner = run_owner(creator)
    if source is not None and not actor_can_investigate(
        organization=organization, actor=creator, project_ids=[]
    ):
        raise PermissionDenied
    if anomaly is not None and not actor_can_investigate(
        organization=organization, actor=creator, project_ids=anomaly.project_ids
    ):
        raise PermissionDenied
    with transaction.atomic(using=router.db_for_write(WorkflowRun)):
        run, created = WorkflowRun.objects.get_or_create(
            organization=organization,
            request_id=UUID(checkpoint["request_id"]),
            defaults={
                "uuid": UUID(checkpoint["id"]),
                "checkpoint": checkpoint,
                "definition": definition,
                **owner,
            },
        )
        if created:
            if definition.get("notebook"):
                if destination is None:
                    raise serializers.ValidationError("Missing notebook destination.")
                target = None
                if destination.get("notebookId") is not None:
                    target = (
                        Notebook.objects.select_for_update()
                        .filter(
                            organization=organization, pk=destination["notebookId"], status="active"
                        )
                        .get_or_none()
                    )
                    if target is None:
                        if destination.get("previousRunId"):
                            raise StaleWorkflow("The notebook is no longer active.")
                        raise serializers.ValidationError("Unknown notebook.")
                try:
                    new_source_notebook = False
                    if source is not None:
                        target, new_source_notebook = _breach_notebook(
                            organization,
                            source,
                            checkpoint["input"]["detector_id"],
                            destination["projectIds"],
                            creator,
                        )
                    elif anomaly is not None:
                        target, new_source_notebook = get_or_create_anomaly_notebook(
                            organization=organization,
                            anomaly=anomaly,
                            request_id=run.request_id,
                            creator=creator,
                        )
                    notebook = open_workflow_notebook(
                        organization,
                        run.uuid,
                        destination=target,
                        previous_run_id=UUID(destination["previousRunId"])
                        if destination.get("previousRunId")
                        else None,
                        generate_placeholder_title=new_source_notebook
                        or (
                            target is not None
                            and (
                                (target.workflow_launch or {}).get("requestId")
                                == str(run.request_id)
                                or (
                                    target.source_type == NotebookSourceType.METRIC_OPEN_PERIOD
                                    and (target.source_key or "").startswith("v2:")
                                    and run.request_id == workflow_launch_request_id(target.id)
                                )
                            )
                        ),
                        title=definition["name"],
                        project_ids=destination["projectIds"],
                        creator={
                            "created_by_id": run.user_id,
                            "created_by_org_auth_token_id": None,
                            "created_by_service_account_id": run.service_account_id,
                        },
                    )
                except NotebookSourceNotFound as exc:
                    raise serializers.ValidationError(
                        {"source": "Unknown metric open period."}
                    ) from exc
                except NotebookValidationError as exc:
                    raise serializers.ValidationError(exc.errors) from exc
                if (
                    definition["name"] == ANOMALY_INVESTIGATION_WORKFLOW
                    and (
                        target is None
                        or (
                            target.source_type == NotebookSourceType.DETECTOR
                            and target.source_key in (run.request_id.hex, str(run.request_id))
                        )
                    )
                    and checkpoint["input"].get("type") == "anomaly"
                ):
                    highlight = anomaly_highlight(checkpoint["input"], destination["projectIds"])
                    if highlight:
                        notebook.update(source={**notebook.source, "highlightQuery": highlight})
                if notebook.workflow_launch:
                    notebook.update(workflow_launch=None)
                run.checkpoint = {**checkpoint, "notebook_id": notebook.id}
                run.save(update_fields=["checkpoint"])
            save_nodes(run, nodes)
        elif any(
            run.checkpoint[key] != checkpoint[key]
            for key in ("workflow_id", "input", "max_attempts", "execution_identity")
        ):
            raise StaleWorkflow("Request ID already used for another workflow.")
        return run, created


def cancel_notebook_workflows(notebook: Notebook) -> None:
    """Fence pending writes and leave claimed Explorer children due for Seer's stop sweep."""
    bindings = NotebookWorkflowRun.objects.filter(notebook=notebook).values("run_id")
    runs = WorkflowRun.objects.select_for_update().filter(
        organization_id=notebook.organization_id,
        uuid__in=bindings,
        checkpoint__status__in=["pending", "running", "awaiting_input"],
    )
    now = timezone.now()
    for run in runs:
        for node in run.nodes.exclude(checkpoint__status__in=["succeeded", "failed", "cancelled"]):
            saved = node.checkpoint
            if saved["state"].get("kind") == "llm":
                saved.update(lease_token=None, lease_expires_at=None)
                saved["state"]["dispatch_token"] = None
                due = None
            else:
                due = now if saved["attempt"] else None
            saved.update(status="cancelled", next_check_at=due.isoformat() if due else None)
            node.update(checkpoint=saved, next_check_at=due)
        if clock := run.checkpoint.get("active_clock"):
            if since := clock.get("since"):
                clock["seconds"] += max(0, (now - datetime.fromisoformat(since)).total_seconds())
                clock["since"] = None
        run.checkpoint.update(status="cancelled", finished_at=now.isoformat(), next_check_at=None)
        run.update(checkpoint=run.checkpoint, version=run.version + 1)

    if runs or notebook.workflow_launch:
        notebook_id = notebook.id
        using = router.db_for_write(WorkflowRun)
        if (notebook.source_key or "").startswith("v2:metric_open_period:"):
            transaction.on_commit(
                lambda: process_investigation_updates.delay(investigation_id=notebook_id),
                using=using,
            )
        transaction.on_commit(
            lambda: finish_investigation_executions.delay(investigation_id=notebook_id),
            using=using,
        )


def worker_snapshot(run: WorkflowRun) -> dict[str, Any]:
    return {
        "run": {k: v for k, v in run.checkpoint.items() if k != "usage"},
        "version": run.version,
        "nodes": list(run.nodes.order_by("id").values_list("checkpoint", flat=True)),
    }


def update_checkpoint(run: WorkflowRun, data: dict[str, Any]) -> None:
    using = router.db_for_write(WorkflowRun)
    with transaction.atomic(using=using):
        run = WorkflowRun.objects.select_for_update().get(pk=run.pk)
        if run.version != data["version"]:
            raise StaleWorkflow()
        if lease := data.get("lease"):
            node = run.nodes.filter(uuid=lease["node"]).get_or_none()
            if (
                node is None
                or node.checkpoint.get("lease_token") != lease["token"]
                or not node.checkpoint.get("lease_expires_at")
            ):
                raise StaleWorkflow()
            expires = serializers.DateTimeField().to_internal_value(
                node.checkpoint["lease_expires_at"]
            )
            if expires <= timezone.now():
                raise StaleWorkflow()
        now = timezone.now()
        previous = run.checkpoint
        clock = previous.get("active_clock", {})
        since = (
            clock.get("since")
            if clock
            else (previous.get("started_at") if previous["status"] == "running" else None)
        )
        mutable = {
            "steering",
            "followups",
            "started_at",
            "finished_at",
            "status",
            "error",
            "next_check_at",
            "notebook_id",
            "notebook_writer_uuid",
        }
        run.checkpoint = {
            **run.checkpoint,
            **{k: v for k, v in data["run"].items() if k in mutable},
        }
        if "usage" in data:
            run.checkpoint["usage"] = data["usage"]
        events = save_nodes(run, data["nodes"], event_version=run.version + 1)
        if any(
            n["node_id"] == "notebook/metadata" and n["status"] == "succeeded"
            for n in data["nodes"]
        ):
            run.checkpoint["report_ready"] = True
        ticking = (
            run.checkpoint["status"] == "running"
            and run.checkpoint.get("started_at")
            and not run.checkpoint.get("report_ready")
        )
        seconds = clock.get("seconds", 0)
        if since and not ticking:
            end = parse_datetime(run.checkpoint.get("finished_at") or "") or now
            seconds += max(0, (end - datetime.fromisoformat(since)).total_seconds())
        run.checkpoint["active_clock"] = {
            "seconds": seconds,
            "since": (since or (now.isoformat() if clock else run.checkpoint["started_at"]))
            if ticking
            else None,
        }
        run.version += 1
        run.save(update_fields=("checkpoint", "version", "date_updated"))

        if events:
            WorkflowRunEvent.objects.using(using).bulk_create(events)
            transaction.on_commit(partial(enqueue_workflow_run_events, run.id), using=using)
        status_changed = previous.get("status") != run.checkpoint.get("status")
        if previous.get("notebook_id") and (events or status_changed):
            notebook_id = int(previous["notebook_id"])
            if (
                # For now, only update Slack and other entrypoints for alert-started breached metric investigations.
                # Matches Notebook query in process_investigation_updates
                run.definition.get("name") == "breached_metrics"
                and run.checkpoint.get("input", {}).get("type") != "manual"
            ):
                transaction.on_commit(
                    lambda: process_investigation_updates.delay(investigation_id=notebook_id),
                    using=using,
                )
            transaction.on_commit(
                lambda: finish_investigation_executions.delay(investigation_id=notebook_id),
                using=using,
            )
            transaction.on_commit(
                lambda: enqueue_work_object_update(run, events, status_changed=status_changed),
                using=using,
            )


def public_snapshot(run: WorkflowRun, *, activity: bool) -> dict[str, Any]:
    saved = run.checkpoint
    definition = run.definition
    nodes = []
    output = None
    notebook = bool(definition.get("notebook"))
    output_name = "notebook/write" if notebook else definition["output"].removeprefix("$")
    for row in run.nodes.order_by("id"):
        node = row.checkpoint
        state = node["state"]
        name = node["node_id"]
        if name == output_name:
            output = state.get("output")
        dependencies = state.get("dependencies")
        if dependencies is None:
            dependencies = (
                list(definition["nodes"])
                if name == "notebook/write"
                else ["notebook/write"]
                if name in ("notebook/metadata", "notebook/next_steps")
                else []
            )
        nodes.append(
            {
                "id": str(row.uuid),
                "name": name,
                "status": node["status"],
                "dependencies": dependencies,
                "role": state.get("role"),
                "kind": state.get("kind") or state.get("definition", {}).get("kind", "agent"),
                "phase": state.get("phase"),
                "progress": state.get("progress"),
                "usage": state.get("usage", {}),
                "updatedAt": row.date_updated,
                "nextCheckAt": node["next_check_at"],
                "attempts": activity_snapshots(row.activity) if activity else [],
                "parent": state.get("parent_id"),
                "item": node["item_index"],
                "round": state.get("round"),
                "attempt": node["attempt"],
                "child": node["explorer_run_id"],
                "error": state.get("error"),
                "input": state.get("items", state.get("input_value", state.get("input"))),
                "output": state.get("output"),
            }
        )
    return {
        "id": str(run.uuid),
        "status": saved["status"],
        "done": saved["status"] in ("failed", "cancelled", "succeeded"),
        "notebook": notebook,
        "notebookId": str(saved["notebook_id"]) if saved.get("notebook_id") else None,
        "createdAt": run.date_added,
        "finishedAt": saved.get("finished_at"),
        "error": saved.get("error"),
        "workflow": definition,
        "input": saved["input"],
        "output": output if not notebook or saved["status"] == "succeeded" else None,
        "maxAttempts": saved["max_attempts"],
        "nodes": nodes,
        "usage": saved.get("usage", {"usages": []}),
        "version": run.version,
    }


@dataclass(frozen=True)
class WorkflowRecoveryClaim:
    node_ids: list[UUID]
    retry_at: datetime

    def acknowledge(self) -> None:
        # A late response must not postpone a newer claim or an explicit wake-up.
        WorkflowNodeRun.objects.filter(
            uuid__in=self.node_ids,
            next_check_at=self.retry_at,
            checkpoint__status="awaiting_input",
            checkpoint__next_check_at=None,
        ).update(next_check_at=timezone.now() + PAUSED_RECOVERY_INTERVAL)


def claim_due_nodes(
    organization_id: int, *, run: WorkflowRun | None = None
) -> WorkflowRecoveryClaim:
    now = timezone.now()
    retry_at = now + RECOVERY_CLAIM_TTL
    with transaction.atomic(using=router.db_for_write(WorkflowNodeRun)):
        due = WorkflowNodeRun.objects.select_for_update(skip_locked=True, of=("self",)).filter(
            run__organization_id=organization_id, next_check_at__lte=now
        )
        if run is not None:
            due = due.filter(run=run)
        node_ids = list(
            due.order_by("next_check_at", "id").values_list("uuid", flat=True)[:RECOVERY_BATCH_SIZE]
        )
        WorkflowNodeRun.objects.filter(uuid__in=node_ids).update(next_check_at=retry_at)
    return WorkflowRecoveryClaim(node_ids, retry_at)
