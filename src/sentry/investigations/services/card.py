"""
What an investigation's card shows: its status, next step, trigger and chart. The Slack Work
Object card (`sentry.integrations.slack.work_objects.investigations`) shows them, and they
don't depend on Slack, so anything else that shows the investigation can use them too.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, TypedDict

from django.core.cache import cache

from sentry import features
from sentry.api.helpers.error_upsampling import (
    are_any_projects_error_upsampled,
    transform_query_columns_for_error_upsampling,
)
from sentry.api.serializers import serialize
from sentry.api.serializers.snuba import SnubaTSResultSerializer
from sentry.charts import backend as charts
from sentry.charts.types import ChartSize, ChartType
from sentry.constants import ObjectStatus
from sentry.incidents.charts import build_metric_alert_chart
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.typings.metric_detector import AlertContext, OpenPeriodContext
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.workflow_report import get_participants
from sentry.investigations.types import InvestigationParticipant
from sentry.models.environment import Environment
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notebooks.models import Notebook, NotebookActionRequest, NotebookWorkflowRun
from sentry.notebooks.models.notebook import NotebookSourceType, NotebookStatus
from sentry.notebooks.services.action_requests import LIVE_STATES
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.fields import get_function_alias
from sentry.search.events.types import SnubaParams
from sentry.snuba import errors
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription
from sentry.snuba.query_sources import QuerySource
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.utils.dates import outside_retention_with_modified_start, validate_interval
from sentry.workflow_engine.endpoints.serializers.detector_serializer import DetectorSerializer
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
# Higher resolution charts have one size, the one metric alerts use, on the card and in the
# flexpane. They are drawn at twice the pixel density, so the image is 1200 by 400.
HIGHER_RESOLUTION_CHART_SIZE: ChartSize = {"width": 600, "height": 200}


def get_latest_workflow(
    notebook: Notebook,
) -> tuple[NotebookWorkflowRun | None, WorkflowRun | None]:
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
            detector_serialized_response=serialize(detector, None, DetectorSerializer()),
            size=size,
        )
        cache.set(
            cache_key,
            chart_url,
            timeout=CLOSED_CHART_TTL if open_period.date_ended else OPEN_CHART_TTL,
        )
        return chart_url
    except Exception:
        # A missing chart shouldn't stop the rest of the card from rendering.
        logger.exception("slack.investigation.chart_failed", extra={"notebook_id": notebook.id})
        return None


@dataclass(frozen=True)
class InvestigationCardFields:
    title: str
    summary: str | None
    status: str
    participants: list[InvestigationParticipant]
    chart_url: str | None
    chart_alt_text: str
    last_modified: datetime
    next_step: str | None
    """Only gathered when asked for, since it costs a query."""


def get_investigation_card_fields(
    notebook: Notebook, *, include_next_step: bool = False
) -> InvestigationCardFields:
    """
    What an investigation's card shows: the Slack card (`build_investigation_entity`) and
    notifications that show the investigation outside Slack, such as email.
    """
    binding, run = get_latest_workflow(notebook)
    next_step = get_next_step(binding=binding) if include_next_step else None
    return InvestigationCardFields(
        title=notebook.title,
        summary=notebook.summary or None,
        status=get_status(notebook=notebook, run=run),
        participants=get_participants(run),
        chart_url=get_investigation_chart(notebook),
        chart_alt_text=get_trigger_name(notebook) or "Breached metric",
        last_modified=max(notebook.date_updated, run.date_updated)
        if run
        else notebook.date_updated,
        next_step=next_step.title if next_step else None,
    )
