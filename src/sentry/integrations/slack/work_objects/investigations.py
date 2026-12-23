from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from slack_sdk.models.metadata import (
    EntityCustomField,
    EntityMetadata,
    EntityStringField,
    EntityTimestampField,
    IncidentEntityFields,
)

from sentry.charts.types import ChartSize
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.integrations.slack.work_objects.base import (
    SlackWorkObjectLinkType,
    build_entity,
    image_field,
    markdown_field,
    slack_users,
    text_field,
    users_field,
)
from sentry.investigations.services.card import (
    get_investigation_chart,
    get_latest_workflow,
    get_next_step,
    get_status,
    get_trigger_name,
)
from sentry.investigations.services.workflow_report import get_participants, notebook_report
from sentry.models.organization import Organization
from sentry.notebooks.access import has_notebooks_access
from sentry.notebooks.models import Notebook, NotebookActionRequest, NotebookWorkflowRun
from sentry.notebooks.models.notebook import NotebookSourceType
from sentry.notebooks.services.action_requests import LIVE_STATES
from sentry.snuba.dataset import Dataset
from sentry.users.services.user.model import RpcUser
from sentry.utils import json
from sentry.utils.safe import get_path

logger = logging.getLogger(__name__)

# The flexpane has room for the size other Slack unfurls render their charts at.
DETAIL_CHART_SIZE: ChartSize = {"width": 1200, "height": 400}
THRESHOLD_SYMBOLS = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤"}
ENTITY_TYPE = "slack#/entities/incident"
DISPLAY_TYPE = "Investigation"
# The flexpane has room for more people than the unfurl card.
MAX_DETAIL_USERS = 10
MAX_NEXT_STEPS = 5

SOURCE_LABELS = {
    NotebookSourceType.MANUAL: "Manual",
    NotebookSourceType.METRIC_OPEN_PERIOD: "Breached Metrics",
    NotebookSourceType.DETECTOR: "Detector",
}
# https://docs.slack.dev/messaging/work-objects-implementation/#supported-properties-for-a-field
STATUS_COLORS = {
    "Draft": "gray",
    "Investigating": "yellow",
    "Needs Input": "yellow",
    "Complete": "blue",
    "Failed": "red",
    "Cancelled": "gray",
    "Archived": "gray",
}


def get_notebook(
    *, organization: Organization, notebook_id: str, actor: RpcUser | None = None
) -> Notebook | None:
    if not has_notebooks_access(organization, actor=actor) or not notebook_id.isdigit():
        return None
    return Notebook.objects.select_related("organization").get_or_none(
        id=int(notebook_id), organization_id=organization.id
    )


def get_next_steps(*, binding: NotebookWorkflowRun | None) -> list[NotebookActionRequest]:
    if binding is None:
        return []
    requests = NotebookActionRequest.objects.filter(
        notebook_id=binding.notebook_id, workflow_run=binding, state__in=LIVE_STATES
    )
    revision = (
        requests.order_by("-producer_revision").values_list("producer_revision", flat=True).first()
    )
    if revision is None:
        return []
    return list(
        requests.filter(producer_revision=revision).order_by("-primary", "id")[:MAX_NEXT_STEPS]
    )


def _code(value: Any) -> str:
    # Code spans show their text as is, so only a backtick, which would close one early, changes.
    return f"`{str(value).replace('`', "'")}`"


def _query_line(measure: Any, query: Any, environment: Any) -> str:
    return "".join(
        [
            _code(measure),
            f" where {_code(query)}" if query else "",
            f" in {_code(environment)}" if environment else "",
        ]
    )


def get_query_url(highlight: Mapping[str, Any], organization: Organization) -> str | None:
    """Explore (spans) or Discover (errors), showing the data the chart does, to query further."""
    query = highlight.get("snubaQuery") or {}
    aggregate = query.get("aggregate")
    if not aggregate:
        return None
    # An empty environment means events without one; the query already filters for that.
    params = {
        "project": highlight.get("projectId"),
        "environment": query.get("environment"),
        "start": highlight.get("start"),
        "end": highlight.get("end"),
        "query": query.get("query"),
    }
    if query.get("dataset") == Dataset.EventsAnalyticsPlatform.value:
        path = "explore/traces"
        params["visualize"] = json.dumps({"yAxes": [aggregate]})
    else:
        path = "discover/results"
        params |= {
            "dataset": "errors",
            "queryDataset": "error-events",
            "yAxis": aggregate,
            "field": aggregate,
        }
    return organization.absolute_url(
        f"/organizations/{organization.slug}/{path}/",
        query=urlencode({key: value for key, value in params.items() if value}),
    )


def get_breached_metric_query(monitor: Mapping[str, Any]) -> str | None:
    """
    What the chart measures, from the breach snapshot, as markdown, e.g.
    "`count() > 100` where `is:unresolved` in `production`".
    """
    # shortcut: anomaly detection monitors have no threshold, so only the aggregate shows.
    thresholds = [
        condition
        for condition in monitor.get("conditions") or []
        if condition.get("result") and condition.get("type") in THRESHOLD_SYMBOLS
    ]
    # The highest priority condition is the one that breached.
    alert = max(thresholds, key=lambda condition: condition["result"], default=None)
    aggregate = monitor.get("aggregate")
    measure = (
        f"{aggregate} {THRESHOLD_SYMBOLS[alert['type']]} {alert['comparison']}"
        if aggregate and alert
        else aggregate
    )
    if not measure:
        return None
    return _query_line(measure, monitor.get("query"), monitor.get("environment"))


def get_investigation_query(notebook: Notebook) -> str | None:
    """
    What the investigation's chart measures, as markdown, then a link to query the same data.
    """
    highlight = notebook.source.get("highlightQuery") or {}
    if notebook.source_type == NotebookSourceType.METRIC_OPEN_PERIOD:
        monitor = (notebook.source.get("snapshot") or {}).get("monitor") or {}
        line = get_breached_metric_query(monitor)
    else:
        query = highlight.get("snubaQuery") or {}
        aggregate = query.get("aggregate")
        line = (
            _query_line(aggregate, query.get("query"), query.get("environment"))
            if aggregate
            else None
        )
    if not line:
        return None
    url = get_query_url(highlight, notebook.organization)
    return f"{line} ([View in Sentry]({url}))" if url else line


def get_investigation_query_summary(notebook: Notebook) -> str | None:
    summary = get_path(notebook.source, "highlightQuery", "summary")
    # Seer writes the summary, so escape it to keep it from mentioning anyone.
    return (escape_slack_text(summary) or None) if isinstance(summary, str) else None


def get_investigation_trigger(notebook: Notebook) -> str | None:
    return (
        "\n\n".join(
            value
            for value in (
                get_investigation_query_summary(notebook),
                get_investigation_query(notebook),
            )
            if value
        )
        or None
    )


def get_trigger_fields(notebook: Notebook, chart_url: str | None) -> list[EntityCustomField | None]:
    return [
        markdown_field(key="trigger", label="Trigger", value=get_investigation_trigger(notebook)),
        # Unlabeled so the chart looks like part of the trigger field above it.
        image_field(
            key="trigger_chart",
            label="",
            image_url=chart_url,
            alt_text=get_trigger_name(notebook),
        ),
    ]


def get_monitor_link(notebook: Notebook) -> str | None:
    """The breached monitor, linked to its page, as markdown."""
    if notebook.source_type != NotebookSourceType.METRIC_OPEN_PERIOD:
        return None
    monitor = (notebook.source.get("snapshot") or {}).get("monitor") or {}
    detector_id, name = str(monitor.get("id") or ""), monitor.get("name")
    if not detector_id.isdigit() or not name:
        return None
    organization = notebook.organization
    url = organization.absolute_url(f"/organizations/{organization.slug}/monitors/{detector_id}/")
    # Brackets would end the link text early; escaping keeps the name from mentioning anyone.
    text = escape_slack_text(str(name)).replace("[", "(").replace("]", ")")
    return f"[{text}]({url})"


def build_investigation_entity(
    *,
    notebook: Notebook,
    integration: Integration | RpcIntegration,
    app_unfurl_url: str | None = None,
    title: str | None = None,
    summary: str | None = None,
) -> EntityMetadata:
    """
    The Work Object for a v2 investigation. Unfurls pass the shared link as `app_unfurl_url`;
    messages that carry or update the Work Object leave it out, which hides the card's refresh
    button. Messages posted before the notebook is written pass their own `title` and `summary`.
    """
    binding, run = get_latest_workflow(notebook)
    next_step = get_next_step(binding=binding) if app_unfurl_url else None
    status = get_status(notebook=notebook, run=run)
    return build_entity(
        organization=notebook.organization,
        object_id=str(notebook.id),
        link_type=SlackWorkObjectLinkType.INVESTIGATION,
        entity_type=ENTITY_TYPE,
        display_type=DISPLAY_TYPE,
        url=notebook.get_absolute_url(),
        app_unfurl_url=app_unfurl_url,
        title=title or notebook.title,
        last_modified=max(notebook.date_updated, run.date_updated)
        if run
        else notebook.date_updated,
        fields=IncidentEntityFields(
            status=EntityStringField(value=status, tag_color=STATUS_COLORS[status])
        ),
        custom_fields=[
            # Slack labels the standard description field, so the summary is a custom field.
            text_field(key="summary", label="", value=summary or notebook.summary),
            image_field(
                key="chart",
                # Slack doesn't show image labels, but they're the image's alt text.
                label=get_trigger_name(notebook) or "Breached metric",
                image_url=get_investigation_chart(notebook),
            ),
            text_field(
                key="next_step",
                label="Next step",
                value=next_step.title if next_step else None,
            ),
            users_field(
                key="participants",
                label="Participants",
                users=slack_users(
                    integration=integration,
                    organization_id=notebook.organization_id,
                    people=get_participants(run),
                ),
            ),
        ],
        display_order=["summary", "chart", "next_step", "status", "participants"],
        # The card's refresh button asks the app to unfurl the message's link again, but Slack
        # never asks an app to unfurl its own messages. Changes reach the cards we post through
        # update_investigation_work_object instead.
        is_refreshable=None if app_unfurl_url else False,
    )


# Not called for now: build_alert_details replaces it while we try the Slack alert. Kept with
# tasks.handle_card_events, so that going back to the card also brings back its side panel.
def build_investigation_details(
    *, notebook: Notebook, integration: Integration | RpcIntegration
) -> EntityMetadata:
    """
    Flexpane metadata for `entity.presentDetails`. Unlike the unfurl card, this is only shown to
    one linked org member, so it carries the whole investigation.
    """
    binding, run = get_latest_workflow(notebook)
    next_step = get_next_step(binding=binding)
    status = get_status(notebook=notebook, run=run)
    report = notebook_report(notebook)
    description = notebook.summary or notebook.summary_description
    chart_url = get_investigation_chart(notebook, size=DETAIL_CHART_SIZE)

    # Only the hypotheses Seer supported; the rest are left to the investigation page.
    supported = [
        hypothesis
        for hypothesis in (report["hypotheses"] if report else [])
        if hypothesis.get("effectiveStatus") == "supported"
    ]
    hypothesis_fields = [
        text_field(
            key=f"hypothesis_{index}",
            label="Hypothesis",
            value="\n\n".join(
                str(part)
                for part in (
                    hypothesis.get("statement"),
                    (hypothesis.get("agentVerdict") or {}).get("rationale"),
                )
                if part
            ),
        )
        for index, hypothesis in enumerate(supported, start=1)
    ]
    return build_entity(
        organization=notebook.organization,
        object_id=str(notebook.id),
        link_type=SlackWorkObjectLinkType.INVESTIGATION,
        entity_type=ENTITY_TYPE,
        display_type=DISPLAY_TYPE,
        url=notebook.get_absolute_url(),
        app_unfurl_url=None,
        title=notebook.title,
        last_modified=max(notebook.date_updated, run.date_updated)
        if run
        else notebook.date_updated,
        fields=IncidentEntityFields(
            status=EntityStringField(value=status, tag_color=STATUS_COLORS[status]),
            date_created=EntityTimestampField(value=int(notebook.date_added.timestamp())),
            description=EntityStringField(value=description, format="markdown")
            if description
            else None,
        ),
        custom_fields=[
            text_field(
                key="next_step", label="Next step", value=next_step.title if next_step else None
            ),
            text_field(
                key="next_step_rationale",
                label="Why this step",
                value=next_step.rationale if next_step else None,
            ),
            *hypothesis_fields,
            *get_trigger_fields(notebook, chart_url),
            markdown_field(key="monitor", label="Monitor", value=get_monitor_link(notebook)),
            text_field(
                key="source",
                label="Origin",
                value=SOURCE_LABELS[NotebookSourceType(notebook.source_type)],
                long=False,
                tag_color="gray",
            ),
            users_field(
                key="participants",
                label="Participants",
                users=slack_users(
                    integration=integration,
                    organization_id=notebook.organization_id,
                    people=get_participants(run),
                    limit=MAX_DETAIL_USERS,
                ),
            ),
        ],
        display_order=[
            "description",
            "status",
            "next_step",
            "next_step_rationale",
            *(field.key for field in hypothesis_fields if field is not None),
            "trigger",
            "trigger_chart",
            "monitor",
            "source",
            "date_created",
            "participants",
        ],
    )


def build_alert_details(
    *, notebook: Notebook, integration: Integration | RpcIntegration
) -> EntityMetadata:
    binding, run = get_latest_workflow(notebook)
    summary = notebook.summary_description or notebook.summary
    next_steps = get_next_steps(binding=binding)
    chart_url = get_investigation_chart(notebook, size=DETAIL_CHART_SIZE)
    return build_entity(
        organization=notebook.organization,
        object_id=str(notebook.id),
        link_type=SlackWorkObjectLinkType.INVESTIGATION,
        entity_type=ENTITY_TYPE,
        display_type=DISPLAY_TYPE,
        url=notebook.get_absolute_url(),
        app_unfurl_url=None,
        title=notebook.title,
        last_modified=max(notebook.date_updated, run.date_updated)
        if run
        else notebook.date_updated,
        fields=IncidentEntityFields(),
        custom_fields=[
            text_field(key="summary", label="Summary", value=summary or None),
            text_field(
                key="next_steps",
                label="Next steps",
                value="\n".join(f"• {step.title}" for step in next_steps) or None,
            ),
            *get_trigger_fields(notebook, chart_url),
            markdown_field(key="monitor", label="Monitor", value=get_monitor_link(notebook)),
            users_field(
                key="participants",
                label="Participants",
                users=slack_users(
                    integration=integration,
                    organization_id=notebook.organization_id,
                    people=get_participants(run),
                    limit=MAX_DETAIL_USERS,
                ),
            ),
        ],
        display_order=[
            "summary",
            "next_steps",
            "trigger",
            "trigger_chart",
            "monitor",
            "participants",
        ],
    )
