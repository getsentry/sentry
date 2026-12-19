from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, TypedDict
from urllib.parse import urlencode

from django.core.cache import cache
from slack_sdk.models.metadata import (
    EntityCustomField,
    EntityMetadata,
    EntityStringField,
    EntityTimestampField,
    IncidentEntityFields,
)

from sentry import features
from sentry.api.helpers.error_upsampling import (
    are_any_projects_error_upsampled,
    transform_query_columns_for_error_upsampling,
)
from sentry.api.serializers.snuba import SnubaTSResultSerializer
from sentry.charts import backend as charts
from sentry.charts.types import ChartSize, ChartType
from sentry.constants import ObjectStatus
from sentry.incidents.charts import build_metric_alert_chart
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.typings.metric_detector import AlertContext, OpenPeriodContext
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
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
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.workflow_report import get_participants, notebook_report
from sentry.models.environment import Environment
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notebooks.access import has_notebooks_access
from sentry.notebooks.models import Notebook, NotebookActionRequest, NotebookWorkflowRun
from sentry.notebooks.models.notebook import NotebookSourceType, NotebookStatus
from sentry.notebooks.services.action_requests import LIVE_STATES
from sentry.notifications.notification_action.metric_alert_registry.handlers.utils import (
    get_detector_serializer,
)
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.fields import get_function_alias
from sentry.search.events.types import SnubaParams
from sentry.snuba import errors
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription
from sentry.snuba.query_sources import QuerySource
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.users.services.user.model import RpcUser
from sentry.utils import json
from sentry.utils.dates import outside_retention_with_modified_start, validate_interval
from sentry.utils.safe import get_path
from sentry.workflow_engine.models import Detector

logger = logging.getLogger(__name__)

# The status of the latest v2 workflow run, from its checkpoint.
RUN_STATUSES = {
    "pending": "Investigating",
    "running": "Investigating",
    "awaiting_input": "Needs Input",
    "succeeded": "Complete",
    "failed": "Failed",
    "cancelled": "Cancelled",
}
# Wide and short, so the chart doesn't take over the card.
CHART_SIZE: ChartSize = {"width": 600, "height": 130}
OPEN_CHART_TTL = 60 * 5
CLOSED_CHART_TTL = 60 * 60 * 24
# The flexpane has room for the size other Slack unfurls render their charts at.
DETAIL_CHART_SIZE: ChartSize = {"width": 1200, "height": 400}
# Higher resolution charts have one size, the one metric alerts use, on the card and in the
# flexpane. They are drawn at twice the pixel density, so the image is 1200 by 400.
HIGHER_RESOLUTION_CHART_SIZE: ChartSize = {"width": 600, "height": 200}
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


def _latest_workflow(notebook: Notebook) -> tuple[NotebookWorkflowRun | None, WorkflowRun | None]:
    binding = NotebookWorkflowRun.objects.filter(notebook=notebook).order_by("-id").first()
    if binding is None:
        return None, None
    run = WorkflowRun.objects.get_or_none(
        organization_id=notebook.organization_id, uuid=binding.run_id
    )
    return binding, run


def get_status(*, notebook: Notebook, run: WorkflowRun | None) -> str:
    if notebook.status == NotebookStatus.ARCHIVED:
        return "Archived"
    if run is None:
        return "Draft"
    return RUN_STATUSES.get(run.checkpoint.get("status"), "Investigating")


def get_next_step(*, binding: NotebookWorkflowRun | None) -> NotebookActionRequest | None:
    """The live primary next step the latest workflow run suggested."""
    if binding is None:
        return None
    return (
        NotebookActionRequest.objects.filter(
            notebook_id=binding.notebook_id,
            workflow_run=binding,
            primary=True,
            state__in=LIVE_STATES,
        )
        .order_by("-producer_revision", "-id")
        .first()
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


def get_trigger_name(notebook: Notebook) -> str | None:
    monitor = (notebook.source.get("snapshot") or {}).get("monitor") or {}
    return (notebook.source.get("highlightQuery") or {}).get("title") or monitor.get("name")


def get_anomaly_chart_style_and_size(
    organization: Organization, size: ChartSize
) -> tuple[ChartType, ChartSize]:
    if features.has("organizations:higher-resolution-discover-charts", organization):
        return ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD, HIGHER_RESOLUTION_CHART_SIZE
    return ChartType.SLACK_DISCOVER_TOTAL_PERIOD, size


class AnomalyPeriod(TypedDict):
    start: int
    end: int


def get_anomaly_period(incident_start: str, end: datetime) -> AnomalyPeriod:
    return {
        "start": int(datetime.fromisoformat(incident_start).timestamp()),
        "end": int(end.timestamp()),
    }


def _anomaly_chart(
    notebook: Notebook, highlight: dict[str, Any], style: ChartType, size: ChartSize
) -> str | None:
    organization = notebook.organization
    project = Project.objects.get_or_none(
        id=highlight["projectId"],
        organization=organization,
        status=ObjectStatus.ACTIVE,
        notebookevidenceproject__notebook=notebook,
    )
    end = datetime.fromisoformat(highlight["end"])
    expired, start = outside_retention_with_modified_start(
        datetime.fromisoformat(highlight["start"]), end, organization
    )
    if project is None or expired:
        return None

    query = highlight["snubaQuery"]
    rollup = query["timeWindow"]
    validate_interval(
        timedelta(seconds=rollup),
        ValueError("Invalid highlight interval"),
        end - start,
        top_events=0,
        allow_interval_over_range=False,
    )
    params = SnubaParams(
        organization=organization,
        projects=[project],
        start=start,
        end=end,
        granularity_secs=rollup,
        environments=[Environment.get_for_organization_id(organization.id, query["environment"])]
        if query["environment"]
        else [],
    )
    column = query["aggregate"]
    referrer = Referrer.EXPLORE_SLACK_UNFURL.value
    if query["dataset"] == Dataset.Events.value:
        columns = [column]
        if are_any_projects_error_upsampled(params.project_ids):
            columns = transform_query_columns_for_error_upsampling(columns)
        result = errors.timeseries_query(
            selected_columns=columns,
            query=query["query"],
            snuba_params=params,
            rollup=rollup,
            referrer=referrer,
            query_source=QuerySource.SENTRY_BACKEND,
        )
        column = get_function_alias(column)
    elif query["dataset"] == Dataset.EventsAnalyticsPlatform.value:
        result = Spans.run_timeseries_query(
            params=params,
            query_string=query["query"],
            y_axes=[column],
            referrer=referrer,
            sampling_mode=None,
            config=SearchResolverConfig(zerofill_timeseries=False),
        )
    else:
        return None
    if not any(row.get(column) is not None for row in result.data["data"]):
        return None
    stats = SnubaTSResultSerializer(organization, None, None).serialize(result, column)
    chart_data: dict[str, Any] = {"seriesName": highlight["title"], "stats": stats}
    incident_start = highlight.get("incidentStart")
    # Sent with the higher resolution style only, so the standard chart stays as it is.
    if incident_start and style == ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD:
        chart_data["anomalyPeriod"] = get_anomaly_period(incident_start, end)
    return charts.generate_chart(style, chart_data, size=size)


def get_investigation_chart(notebook: Notebook, size: ChartSize = CHART_SIZE) -> str | None:
    if not charts.is_enabled():
        return None
    try:
        if notebook.source_type != NotebookSourceType.METRIC_OPEN_PERIOD:
            if highlight := notebook.source.get("highlightQuery"):
                style, size = get_anomaly_chart_style_and_size(notebook.organization, size)
                chart_url = cache.get_or_set(
                    f"slack-work-object:anomaly-chart:{notebook.id}:{size['width']}x{size['height']}",
                    lambda: _anomaly_chart(notebook, highlight, style, size),
                    OPEN_CHART_TTL,
                )
                logger.info(
                    "slack.investigation.anomaly_chart",
                    extra={"notebook_id": notebook.id, "has_image": bool(chart_url)},
                )
                return chart_url
            return None
        ref = notebook.source.get("ref") or {}
        monitor = (notebook.source.get("snapshot") or {}).get("monitor") or {}
        organization = notebook.organization
        open_period = GroupOpenPeriod.objects.get_or_none(
            id=ref.get("openPeriodId"),
            group_id=ref.get("groupId"),
            group__project__organization_id=organization.id,
        )
        if open_period is None:
            return None
        # build_metric_alert_chart draws the higher resolution chart behind the same flag.
        if features.has("organizations:higher-resolution-metric-monitor-chart", organization):
            size = HIGHER_RESOLUTION_CHART_SIZE
        # Renders run inside Slack's webhook timeout, so repeat shares and retries reuse the chart.
        # A closed period's chart won't change; an open one's is refreshed after a short TTL.
        ended = open_period.date_ended.timestamp() if open_period.date_ended else "open"
        cache_key = (
            f"slack-work-object:investigation-chart:{notebook.id}:{open_period.id}:{ended}"
            f":{size['width']}x{size['height']}"
        )
        chart_url = cache.get(cache_key)
        if chart_url is not None:
            return chart_url
        detector = Detector.objects.get_or_none(
            id=monitor.get("id"), project__organization_id=organization.id
        )
        if detector is None:
            return None
        # A metric detector has a single snuba query subscription.
        subscription = QuerySubscription.objects.select_related("snuba_query").get_or_none(
            id__in=[
                int(source_id)
                for source_id in detector.data_sources.filter(
                    type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
                ).values_list("source_id", flat=True)
            ],
            project_id=detector.project_id,
        )
        if subscription is None or subscription.snuba_query is None:
            return None
        chart_url = build_metric_alert_chart(
            organization=organization,
            snuba_query=subscription.snuba_query,
            # The chart only reads the detector from this, to find its open periods.
            alert_context=AlertContext(
                name=detector.name,
                action_identifier_id=detector.id,
                threshold_type=None,
                detection_type=AlertRuleDetectionType(detector.config.get("detection_type")),
                comparison_delta=detector.config.get("comparison_delta"),
                sensitivity=None,
                resolve_threshold=None,
                alert_threshold=None,
            ),
            open_period_context=OpenPeriodContext(
                date_started=open_period.date_started,
                date_closed=open_period.date_ended,
                id=open_period.id,
            ),
            subscription=subscription,
            detector_serialized_response=get_detector_serializer(detector),
            size=size,
        )
        cache.set(
            cache_key,
            chart_url,
            timeout=CLOSED_CHART_TTL if open_period.date_ended else OPEN_CHART_TTL,
        )
        return chart_url
    except Exception:
        # A missing chart shouldn't stop the rest of the Work Object from rendering.
        logger.exception("slack.investigation.chart_failed", extra={"notebook_id": notebook.id})
        return None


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


@dataclass(frozen=True)
class InvestigationCardFields:
    title: str
    summary: str | None
    status: str
    participants: list[str]
    chart_url: str | None
    chart_alt_text: str


def get_investigation_card_fields(notebook: Notebook) -> InvestigationCardFields:
    """
    What the investigation's Slack card shows, for notifications that show the investigation
    outside Slack, such as email. Keep in step with `build_investigation_entity`.
    """
    _, run = _latest_workflow(notebook)
    return InvestigationCardFields(
        title=notebook.title,
        summary=notebook.summary or None,
        status=get_status(notebook=notebook, run=run),
        participants=[person["name"] for person in get_participants(run)],
        chart_url=get_investigation_chart(notebook),
        chart_alt_text=get_trigger_name(notebook) or "Breached metric",
    )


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
    binding, run = _latest_workflow(notebook)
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
    binding, run = _latest_workflow(notebook)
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
    binding, run = _latest_workflow(notebook)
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
