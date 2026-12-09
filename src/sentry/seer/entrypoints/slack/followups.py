from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid5

from django.utils import timezone
from slack_sdk.errors import SlackApiError

from sentry import features
from sentry.auth.access import from_user
from sentry.constants import ObjectStatus
from sentry.integrations.slack.integration import SlackIntegration
from sentry.integrations.slack.requests.event import investigation_announcement_organization
from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.integrations.slack.workspace import get_thread_history
from sentry.investigations.models import SlackInvestigationFollowup, WorkflowRun
from sentry.investigations.services.actor_access import (
    user_can_investigate,
    workflow_owner_has_project_access,
)
from sentry.investigations.services.workflow_client import forward_workflow_request
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.notifications.models.notificationthread import (
    NotificationThread,
    NotificationThreadObjectType,
)
from sentry.notifications.platform.types import NotificationSource
from sentry.seer.entrypoints.slack.investigation import _get_install
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_tasks
from sentry.users.services.user import RpcUser
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

_REQUEST_NAMESPACE = UUID("92e638de-e03e-465c-9c4b-c065bc03b1c0")
_FEATURE = "organizations:investigations-slack-followups"
_DELIVERY_MARKER = "sentry_investigation_followup"
_WAITING = {"queued", "running"}
_UNAVAILABLE = "This investigation can't accept follow-ups."


def _bound_run(
    organization: Organization, thread: NotificationThread
) -> tuple[WorkflowRun, Notebook] | None:
    try:
        run_id = UUID(str(thread.provider_data.get("announced_run_id")))
    except ValueError:
        return None
    binding = (
        NotebookWorkflowRun.objects.select_related("notebook")
        .filter(
            organization_id=organization.id,
            notebook_id=thread.object_id,
            notebook__organization_id=organization.id,
            run_id=run_id,
        )
        .get_or_none()
    )
    if binding is None or binding.notebook.status != "active":
        return None
    run = WorkflowRun.objects.filter(organization_id=organization.id, uuid=run_id).get_or_none()
    return (run, binding.notebook) if run is not None else None


def _project_scope(run: WorkflowRun, notebook: Notebook, user: RpcUser) -> list[int] | None:
    organization = run.organization
    if not user_can_investigate(organization, user):
        return None
    if run.user_id is not None:
        if run.user_id != user.id:
            return None
    elif not workflow_owner_has_project_access(organization, run):
        return None

    selected = set(notebook.projects.values_list("id", flat=True))
    evidence = notebook.workflow_evidence_project_ids()
    workflow_input = run.checkpoint.get("input") or {}
    if not isinstance(workflow_input, dict):
        return None
    project_ids = workflow_input.get("project_ids", workflow_input.get("projectIds"))
    if not project_ids and workflow_input.get("project_id"):
        project_ids = [workflow_input["project_id"]]
    if project_ids and (
        not isinstance(project_ids, list)
        or any(type(project_id) is not int or project_id <= 0 for project_id in project_ids)
    ):
        return None
    scope = sorted(set(project_ids or selected))
    required = set(scope) | selected | set(evidence or ())
    projects = Project.objects.filter(organization_id=organization.id, status=ObjectStatus.ACTIVE)
    if scope and evidence != []:
        projects = projects.filter(id__in=required)
    access = from_user(user, organization=organization)
    available_projects = list(projects)
    if not required.issubset({project.id for project in available_projects}) or any(
        not access.has_project_access(project) for project in available_projects
    ):
        return None
    return scope


def _tell_sender(
    install: SlackIntegration, channel_id: str, thread_ts: str, slack_user_id: str, text: str
) -> None:
    install.send_threaded_ephemeral_message(
        channel_id=channel_id,
        slack_user_id=slack_user_id,
        thread_ts=thread_ts,
        renderable={"text": text, "blocks": []},
    )


def submit_slack_followup(
    *,
    organization: Organization,
    install: SlackIntegration,
    user: RpcUser,
    channel_id: str,
    thread_ts: str,
    slack_user_id: str,
    event_id: str | None,
    message_ts: str,
    prompt: str,
) -> bool:
    threads = list(
        NotificationThread.objects.filter(
            integration_id=install.model.id,
            target_id=channel_id,
            thread_identifier=thread_ts,
            key_type=NotificationSource.SEER_INVESTIGATION_CONCLUSION,
            object_type=NotificationThreadObjectType.INVESTIGATION,
            provider_data__has_key="announced_run_id",
        )[:2]
    )
    if not threads:
        if investigation_announcement_organization(install.model, channel_id, thread_ts) is None:
            return False
        _tell_sender(install, channel_id, thread_ts, slack_user_id, _UNAVAILABLE)
        return True
    bound = _bound_run(organization, threads[0]) if len(threads) == 1 else None
    if bound is None:
        _tell_sender(install, channel_id, thread_ts, slack_user_id, _UNAVAILABLE)
        return True
    run, notebook = bound
    projects = _project_scope(run, notebook, user)
    if projects is None:
        _tell_sender(install, channel_id, thread_ts, slack_user_id, _UNAVAILABLE)
        return True
    if not 0 < len(prompt) <= 4000:
        _tell_sender(
            install, channel_id, thread_ts, slack_user_id, "Send a lead of up to 4,000 characters."
        )
        return True

    identity = event_id or f"{channel_id}:{message_ts}"
    request_id = uuid5(_REQUEST_NAMESPACE, f"{install.model.id}:{identity}")
    followup, created = SlackInvestigationFollowup.objects.get_or_create(
        request_id=request_id,
        defaults={
            "run": run,
            "notification_thread_id": threads[0].id,
            "user_id": user.id,
            "slack_user_id": slack_user_id,
            "message": prompt,
            "project_ids": projects,
            "next_check_at": timezone.now(),
        },
    )
    if created:
        deliver_slack_followup.delay(followup_id=followup.id)
    return True


def _seer_status(
    followup: SlackInvestigationFollowup, *, submit: bool
) -> tuple[int, dict[str, Any]]:
    payload = {"workflowRunId": str(followup.run.uuid), "requestId": str(followup.request_id)}
    operation = "followups" if submit else "followups/status"
    data: dict[str, Any] = payload
    if submit:
        data = {**payload, "message": followup.message, "projectIds": followup.project_ids}
    viewer = ViewerContext(
        organization_id=followup.run.organization_id,
        actor=Actor(type=ActorType.USER, actor_id=followup.user_id),
    )
    with viewer_context_scope(viewer):
        response = forward_workflow_request("POST", f"/{operation}", operation=operation, data=data)
    body = response.data if isinstance(response.data, dict) else {}
    if response.status_code < 400 and any(body.get(key) != value for key, value in payload.items()):
        return 502, {}
    return response.status_code, body


def _acknowledge(
    install: SlackIntegration, followup: SlackInvestigationFollowup, thread: NotificationThread
) -> str | None:
    client = install.get_client()
    channel = thread.target_id
    parent_ts = thread.thread_identifier
    request_id = str(followup.request_id)
    if followup.posting_acknowledgement:
        bot_id = client.auth_test().get("bot_id")
        if not bot_id:
            return None
        for message in get_thread_history(
            integration_id=install.model.id,
            channel_id=channel,
            thread_ts=parent_ts,
            oldest=f"{(followup.date_added - timedelta(minutes=1)).timestamp():.6f}",
            include_all_metadata=True,
        ):
            metadata = message.get("metadata") or {}
            if message.get("bot_id") == bot_id and metadata.get("event_type") == _DELIVERY_MARKER:
                if (metadata.get("event_payload") or {}).get("request_id") == request_id:
                    ts = message.get("ts")
                    return ts if isinstance(ts, str) else None
        return None

    # Persist the attempt before posting so an unknown Slack response can be reconciled.
    followup.update(posting_acknowledgement=True)
    try:
        response = client.chat_postMessage(
            channel=channel,
            thread_ts=parent_ts,
            text="Queued for this investigation.",
            metadata={"event_type": _DELIVERY_MARKER, "event_payload": {"request_id": request_id}},
        )
    except SlackApiError as error:
        if error.response.status_code != 429:
            raise
        followup.update(posting_acknowledgement=False)
        return None
    ts = response.get("ts")
    return ts if isinstance(ts, str) else None


@instrumented_task(
    name="sentry.seer.entrypoints.slack.followups.deliver_slack_followup",
    namespace=integrations_tasks,
    processing_deadline_duration=30,
    silo_mode=SiloMode.CELL,
)
def deliver_slack_followup(followup_id: int) -> None:
    from sentry.seer.entrypoints.slack.tasks import _resolve_user

    now = timezone.now()
    claimed = SlackInvestigationFollowup.objects.filter(
        id=followup_id, next_check_at__lte=now
    ).update(next_check_at=now + timedelta(minutes=2))
    if not claimed:
        return
    followup = SlackInvestigationFollowup.objects.select_related("run__organization").get(
        id=followup_id
    )
    organization = followup.run.organization
    thread = NotificationThread.objects.filter(id=followup.notification_thread_id).get_or_none()
    if thread is None or thread.integration_id is None:
        followup.update(next_check_at=None)
        return
    install = _get_install(integration_id=thread.integration_id, organization_id=organization.id)
    bound = _bound_run(organization, thread)
    if install is None or bound is None or bound[0].id != followup.run_id:
        followup.update(next_check_at=None)
        return
    run, notebook = bound
    user = _resolve_user(integration=install.model, slack_user_id=followup.slack_user_id)
    if (
        user is None
        or user.id != followup.user_id
        or _project_scope(run, notebook, user) != followup.project_ids
    ):
        followup.update(next_check_at=None, message="")
        _tell_sender(
            install,
            thread.target_id,
            thread.thread_identifier,
            followup.slack_user_id,
            _UNAVAILABLE,
        )
        return

    code, body = _seer_status(
        followup, submit=not followup.accepted and features.has(_FEATURE, organization)
    )
    if code in (408, 429) or code >= 500:
        return
    if code >= 400 and not followup.accepted:
        followup.update(next_check_at=None, message="")
        _tell_sender(
            install,
            thread.target_id,
            thread.thread_identifier,
            followup.slack_user_id,
            _UNAVAILABLE,
        )
        return

    status = body.get("status") if code < 400 else "stopped"
    if not isinstance(status, str) or status not in (_WAITING | {"succeeded", "failed", "stopped"}):
        return
    if not followup.accepted:
        followup.update(accepted=True, message="")
    acknowledgement_ts = followup.acknowledgement_ts or _acknowledge(install, followup, thread)
    if not acknowledgement_ts:
        return
    if not followup.acknowledgement_ts:
        followup.update(acknowledgement_ts=acknowledgement_ts)
    if status in _WAITING:
        return

    if status == "succeeded":
        text = f"Follow-up complete. <{notebook.get_absolute_url()}|Open investigation>"
    else:
        text = "Seer couldn't complete this follow-up."
    install.update_message(
        channel_id=thread.target_id,
        message_ts=acknowledgement_ts,
        renderable={"text": text, "blocks": []},
    )
    followup.update(next_check_at=None)
    summary = body.get("summary")
    if status == "succeeded" and isinstance(summary, str) and summary:
        _tell_sender(
            install,
            thread.target_id,
            thread.thread_identifier,
            followup.slack_user_id,
            escape_slack_text(summary[:3000]),
        )


@instrumented_task(
    name="sentry.seer.entrypoints.slack.followups.recover_deliveries",
    namespace=integrations_tasks,
    processing_deadline_duration=30,
    silo_mode=SiloMode.CELL,
)
def recover_deliveries() -> None:
    due = SlackInvestigationFollowup.objects.filter(next_check_at__lte=timezone.now())
    for followup_id in due.order_by("next_check_at").values_list("id", flat=True)[:100]:
        deliver_slack_followup.delay(followup_id=followup_id)
