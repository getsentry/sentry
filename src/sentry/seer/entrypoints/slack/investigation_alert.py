from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from slack_sdk.models.blocks import MarkdownTextObject, SectionBlock

from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.integrations.utils.metrics import EventLifecycle
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun
from sentry.investigations.services.workflow_report import get_participants
from sentry.investigations.types import NEXT_STEPS_NODE
from sentry.locks import locks
from sentry.notebooks.models import Notebook
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.seer.entrypoints.metrics import (
    SlackEntrypointEventLifecycleMetric,
    SlackEntrypointInteractionType,
)
from sentry.seer.entrypoints.slack.investigation import (
    _get_announced_threads,
    _get_install,
    announce_investigation,
    has_written_metadata,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.utils.locking import UnableToAcquireLock
from sentry.utils.strings import truncatechars

if TYPE_CHECKING:
    from sentry.utils.locking.lock import Lock

JUDGMENT_SCHEMA = "HypothesisJudgmentArtifact"
MAX_LINE_LENGTH = 600


class AlertLines(TypedDict):
    headline: str
    impact: str | None
    likely_cause: str | None


def post_investigation_alert(
    *,
    investigation: Notebook,
    run: WorkflowRun,
    integration_id: int,
    channel_id: str,
    lines: AlertLines,
) -> None:
    workflow_run_id = str(run.uuid)
    headline = lines["headline"]
    summary = "\n".join(
        f"{label}: {truncatechars(value, MAX_LINE_LENGTH)}"
        for label, value in (
            ("What happened", lines["impact"]),
            ("Likely cause", lines["likely_cause"]),
        )
        if value
    )
    if has_written_metadata(investigation=investigation, workflow_run_id=workflow_run_id):
        headline = investigation.title
        summary = investigation.summary or summary
    announce_investigation(
        investigation=investigation,
        headline=headline,
        summary=summary or lines["headline"],
        workflow_run_id=workflow_run_id,
        integration_id=integration_id,
        channel_id=channel_id,
    )


def send_alert_replies(*, investigation: Notebook, run: WorkflowRun) -> None:
    workflow_run_id = str(run.uuid)
    replies = {
        "participants_sent": _get_participants_text(run),
        "next_steps_sent": _get_next_step_text(run),
    }
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.SEND_THREAD_UPDATE,
        integration_id=None,
        organization_id=investigation.organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {"investigation_id": investigation.id, "workflow_run_id": workflow_run_id}
        )
        try:
            with _get_replies_lock(workflow_run_id).blocking_acquire(initial_delay=0.1, timeout=10):
                for thread in _get_announced_threads(
                    investigation_id=investigation.id, workflow_run_id=workflow_run_id
                ):
                    for sent, text in replies.items():
                        if text is not None:
                            _reply_once(
                                thread=thread,
                                organization_id=investigation.organization_id,
                                sent=sent,
                                text=text,
                                lifecycle=lifecycle,
                            )
        except UnableToAcquireLock:
            lifecycle.record_halt(halt_reason="replies_in_progress")


def _get_replies_lock(workflow_run_id: str) -> Lock:
    # Not the announcement lock: holding that would make the alert's task skip posting.
    return locks.get(
        f"seer:investigation:slack:alert_replies:{workflow_run_id}",
        duration=60,
        name="investigation_alert_replies_slack",
    )


def _reply_once(
    *,
    thread: NotificationThread,
    organization_id: int,
    sent: str,
    text: str,
    lifecycle: EventLifecycle,
) -> None:
    state: dict[str, Any] = thread.provider_data
    if state.get(sent) or thread.integration_id is None:
        return
    install = _get_install(integration_id=thread.integration_id, organization_id=organization_id)
    if install is None:
        lifecycle.record_halt(halt_reason="integration_not_found")
        return
    try:
        response = install.send_threaded_message(
            channel_id=thread.target_id,
            thread_ts=thread.thread_identifier,
            renderable={
                "blocks": [SectionBlock(text=MarkdownTextObject(text=text, verbatim=True))],
                "text": text,
            },
        )
    except IntegrationError as e:
        lifecycle.record_halt(halt_reason=e)
        return
    if response is None:
        lifecycle.record_halt(halt_reason="reply_not_sent")
        return
    thread.update(provider_data={**state, sent: True})


def _get_participants_text(run: WorkflowRun) -> str | None:
    participants = get_participants(run)
    if not participants:
        return None
    people = (
        person["name"]
        if person.get("email") in (None, "", person["name"])
        else f"{person['name']} <{person['email']}>"
        for person in participants
    )
    return "\n".join(["*Participants:*", *(f"• {escape_slack_text(person)}" for person in people)])


def _get_next_step_text(run: WorkflowRun) -> str | None:
    alert_texts = WorkflowNodeRun.objects.filter(
        run_id=run.id, checkpoint__node_id=NEXT_STEPS_NODE, checkpoint__status="succeeded"
    ).values_list("checkpoint__state__output__alertText", flat=True)[:1]
    step = _line(next(iter(alert_texts), None))
    if step is None:
        return None
    return f"*Next steps:* {escape_slack_text(truncatechars(step, MAX_LINE_LENGTH))}"


def get_alert_lines(run_id: int) -> AlertLines | None:
    judgments = (
        WorkflowNodeRun.objects.filter(
            run_id=run_id,
            checkpoint__status="succeeded",
            checkpoint__state__output_schema=JUDGMENT_SCHEMA,
            checkpoint__state__output__verdict="supported",
        )
        .order_by("id")
        .values_list(
            "checkpoint__state__output__confidence",
            "checkpoint__state__output__alert",
            "checkpoint__state__output__shouldPost",
        )
    )
    supported: list[tuple[float, AlertLines]] = []
    for confidence, alert, should_post in judgments:
        written = alert if isinstance(alert, dict) else {}
        headline = _line(written.get("headline"))
        if headline is None or should_post is False:
            continue
        supported.append(
            (
                confidence if isinstance(confidence, (int, float)) else 0,
                AlertLines(
                    headline=headline,
                    impact=_line(written.get("impact")),
                    likely_cause=_line(written.get("likelyCause")),
                ),
            )
        )
    if not supported:
        return None
    _, lines = max(supported, key=lambda judgment: judgment[0])
    return lines


def _line(value: object) -> str | None:
    return (value.strip() or None) if isinstance(value, str) else None
