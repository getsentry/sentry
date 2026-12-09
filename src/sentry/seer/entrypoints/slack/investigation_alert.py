from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, TypedDict

from slack_sdk.models.blocks import (
    Block,
    ContextBlock,
    ImageBlock,
    MarkdownTextObject,
    SectionBlock,
)
from slack_sdk.models.metadata import EntityMetadata, EventAndEntityMetadata, IncidentEntityFields

from sentry.charts.types import ChartSize
from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.integrations.slack.work_objects.base import SlackWorkObjectLinkType, build_entity
from sentry.integrations.slack.work_objects.investigations import (
    DISPLAY_TYPE,
    ENTITY_TYPE,
    get_investigation_chart,
    get_next_steps,
    get_trigger_name,
)
from sentry.integrations.utils.metrics import EventLifecycle
from sentry.investigations.models import WorkflowNodeRun, WorkflowRun
from sentry.investigations.services.workflow_report import get_participants
from sentry.investigations.types import NEXT_STEPS_NODE
from sentry.locks import locks
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.project import Project
from sentry.notebooks.models import Notebook, NotebookWorkflowRun
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.notifications.platform.target import IntegrationNotificationTarget
from sentry.notifications.platform.types import (
    NotificationProviderKey,
    NotificationTargetResourceType,
)
from sentry.seer.entrypoints.metrics import (
    SlackEntrypointEventLifecycleMetric,
    SlackEntrypointInteractionType,
)
from sentry.seer.entrypoints.slack.investigation import (
    SlackInvestigationThreadState,
    _get_announced_threads,
    _get_announcement_lock,
    _get_install,
    _get_investigation_thread,
    _get_metric_open_period,
    has_written_metadata,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.utils.dates import parse_timestamp
from sentry.utils.locking import UnableToAcquireLock
from sentry.utils.strings import truncatechars

if TYPE_CHECKING:
    from sentry.notifications.platform.slack.provider import SlackRenderable
    from sentry.utils.locking.lock import Lock

JUDGMENT_SCHEMA = "HypothesisJudgmentArtifact"
CHART_SIZE: ChartSize = {"width": 1200, "height": 300}
MAX_LINE_LENGTH = 600


class AlertLines(TypedDict):
    headline: str
    impact: str | None
    likely_cause: str | None


def post_investigation_alert(
    *, investigation: Notebook, run: WorkflowRun, integration_id: int, channel_id: str
) -> None:
    workflow_run_id = str(run.uuid)
    with SlackEntrypointEventLifecycleMetric(
        interaction_type=SlackEntrypointInteractionType.ANNOUNCE_INVESTIGATION,
        integration_id=integration_id,
        organization_id=investigation.organization_id,
    ).capture() as lifecycle:
        lifecycle.add_extras(
            {
                "investigation_id": investigation.id,
                "workflow_run_id": workflow_run_id,
                "channel_id": channel_id,
            }
        )
        try:
            with _get_announcement_lock(workflow_run_id).acquire():
                _post_once(
                    investigation=investigation,
                    run=run,
                    integration_id=integration_id,
                    channel_id=channel_id,
                    lifecycle=lifecycle,
                )
        except UnableToAcquireLock:
            lifecycle.record_halt(halt_reason="announcement_in_progress")


def _post_once(
    *,
    investigation: Notebook,
    run: WorkflowRun,
    integration_id: int,
    channel_id: str,
    lifecycle: EventLifecycle,
) -> None:
    workflow_run_id = str(run.uuid)
    if _get_announced_threads(investigation_id=investigation.id, workflow_run_id=workflow_run_id):
        return
    lines = get_alert_lines(run.id)
    if lines is None:
        return
    install = _get_install(
        integration_id=integration_id, organization_id=investigation.organization_id
    )
    if install is None:
        lifecycle.record_halt(halt_reason="integration_not_found")
        return
    renderable = render_investigation_alert(
        investigation=investigation,
        run=run,
        lines=lines,
        open_period=_get_metric_open_period(investigation),
    )
    try:
        response = install.send_notification(
            target=IntegrationNotificationTarget(
                provider_key=NotificationProviderKey(install.model.provider),
                resource_type=NotificationTargetResourceType.CHANNEL,
                resource_id=channel_id,
                integration_id=integration_id,
                organization_id=investigation.organization_id,
            ),
            payload=renderable,
        )
    except (IntegrationError, TimeoutError) as e:
        lifecycle.record_halt(halt_reason=e)
        return
    message_ts = response.get("ts")
    if not message_ts:
        lifecycle.record_halt(halt_reason="announcement_not_sent")
        return
    thread = _get_investigation_thread(
        investigation_id=investigation.id,
        integration_id=integration_id,
        channel_id=channel_id,
        thread_ts=message_ts,
    )
    thread.update(
        provider_data=SlackInvestigationThreadState(
            announced_run_id=workflow_run_id,
            alert_headline=lines["headline"],
            next_steps_sent=False,
            participants_sent=False,
        )
    )


def send_alert_replies(*, investigation: Notebook, run: WorkflowRun) -> None:
    workflow_run_id = str(run.uuid)
    replies = {
        "participants_sent": _get_participants_text(run),
        "next_steps_sent": _get_next_step_text(investigation=investigation, run=run),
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


def render_investigation_alert(
    *,
    investigation: Notebook,
    run: WorkflowRun,
    lines: AlertLines,
    open_period: GroupOpenPeriod | None,
) -> SlackRenderable:
    started_at = _get_started_at(open_period=open_period, run=run)
    project = _get_project(investigation=investigation, open_period=open_period)

    blocks: list[Block] = [SectionBlock(text=MarkdownTextObject(text=_text(lines, started_at)))]
    if chart_url := get_investigation_chart(investigation, size=CHART_SIZE):
        trigger = get_trigger_name(investigation)
        blocks.append(
            ImageBlock(image_url=chart_url, alt_text=trigger or lines["headline"], title=trigger)
        )
    if project is not None:
        blocks.append(
            ContextBlock(
                elements=[MarkdownTextObject(text=f"Project: {escape_slack_text(project.slug)}")]
            )
        )
    named = has_written_metadata(investigation=investigation, workflow_run_id=str(run.uuid))
    title = investigation.title if named else lines["headline"]
    return {
        "blocks": blocks,
        "text": lines["headline"],
        "metadata": EventAndEntityMetadata(entities=[_title_entity(investigation, title=title)]),
    }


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


def _get_next_step_text(*, investigation: Notebook, run: WorkflowRun) -> str | None:
    step = _get_next_step_line(investigation=investigation, run=run)
    if step is None:
        return None
    return f"*Next steps:* {escape_slack_text(truncatechars(step, MAX_LINE_LENGTH))}"


def _get_next_step_line(*, investigation: Notebook, run: WorkflowRun) -> str | None:
    outputs = WorkflowNodeRun.objects.filter(
        run_id=run.id, checkpoint__node_id=NEXT_STEPS_NODE, checkpoint__status="succeeded"
    ).values_list("checkpoint__state__output", flat=True)[:1]
    output = next(iter(outputs), None)
    if not isinstance(output, dict):
        return None
    if line := _line(output.get("alertText")):
        return line
    binding = NotebookWorkflowRun.objects.get_or_none(
        organization_id=investigation.organization_id, notebook=investigation, run_id=run.uuid
    )
    next_steps = get_next_steps(binding=binding)
    return next_steps[0].title if next_steps else None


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
            "checkpoint__state__input__hypothesis__statement",
        )
    )
    supported: list[tuple[float, AlertLines]] = []
    for confidence, alert, should_post, statement in judgments:
        written = alert if isinstance(alert, dict) else {}
        headline = _line(written.get("headline")) or _line(statement)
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


def _get_started_at(
    *, open_period: GroupOpenPeriod | None, run: WorkflowRun | None
) -> datetime | None:
    if open_period is not None:
        return open_period.date_started
    source: dict[str, Any] = (run.checkpoint.get("input") if run else None) or {}
    incident = (source.get("query_windows") or {}).get("incident") or {}
    started_at = incident.get("start") or source.get("detected_at")
    return parse_timestamp(started_at) if isinstance(started_at, str) else None


def _get_project(*, investigation: Notebook, open_period: GroupOpenPeriod | None) -> Project | None:
    if open_period is not None:
        return open_period.project
    project_id = (investigation.source.get("highlightQuery") or {}).get("projectId")
    if project_id is None:
        project_id = (
            investigation.project_links.order_by("id").values_list("project_id", flat=True).first()
        )
    if project_id is None:
        return None
    return Project.objects.get_or_none(id=project_id, organization_id=investigation.organization_id)


def _text(lines: AlertLines, started_at: datetime | None) -> str:
    headline = f"*{escape_slack_text(lines['headline'])}*"
    if started_at is not None:
        headline += f" · since {started_at:%H:%M} UTC"
    rows = [
        (label, value)
        for label, value in (
            ("What happened", lines["impact"]),
            ("Likely cause", lines["likely_cause"]),
        )
        if value
    ]
    return "\n".join(
        [
            headline,
            *(
                f"*{label}:* {escape_slack_text(truncatechars(value, MAX_LINE_LENGTH))}"
                for label, value in rows
            ),
        ]
    )


def _title_entity(investigation: Notebook, *, title: str) -> EntityMetadata:
    return build_entity(
        organization=investigation.organization,
        object_id=str(investigation.id),
        link_type=SlackWorkObjectLinkType.INVESTIGATION,
        entity_type=ENTITY_TYPE,
        display_type=DISPLAY_TYPE,
        url=investigation.get_absolute_url(),
        app_unfurl_url=None,
        title=title,
        last_modified=investigation.date_updated,
        fields=IncidentEntityFields(),
        custom_fields=[],
        display_order=[],
        is_refreshable=False,
    )
