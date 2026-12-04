from __future__ import annotations

import sentry_sdk
from django.core.cache import cache
from slack_sdk.models.metadata import EntityMetadata, EntityStringField, IncidentEntityFields

from sentry.charts import backend as charts
from sentry.charts.types import ChartSize
from sentry.incidents.charts import build_metric_alert_chart
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.typings.metric_detector import AlertContext, OpenPeriodContext
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.slack.work_objects.base import (
    SlackWorkObjectLink,
    build_entity,
    image_field,
    slack_users,
    text_field,
    users_field,
)
from sentry.investigations.models import WorkflowRun
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.notebooks.access import has_notebooks_access
from sentry.notebooks.models import Notebook, NotebookActionRequest, NotebookWorkflowRun
from sentry.notebooks.models.notebook import NotebookSourceType, NotebookStatus
from sentry.notebooks.services.action_requests import LIVE_STATES
from sentry.notifications.notification_action.metric_alert_registry.handlers.utils import (
    get_detector_serializer,
)
from sentry.snuba.models import QuerySubscription
from sentry.workflow_engine.models import Detector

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


def get_notebook(*, organization: Organization, notebook_id: str) -> Notebook | None:
    if not has_notebooks_access(organization) or not notebook_id.isdigit():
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


def get_breached_metric_chart(notebook: Notebook) -> str | None:
    """
    The metric alert chart for the breach a notebook investigates, built the way metric alert
    notifications build theirs. None when there's no breach, or the chart can't be made.
    """
    if notebook.source_type != NotebookSourceType.METRIC_OPEN_PERIOD or not charts.is_enabled():
        return None
    try:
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
        # Renders run inside Slack's webhook timeout, so repeat shares and retries reuse the chart.
        # A closed period's chart won't change; an open one's is refreshed after a short TTL.
        ended = open_period.date_ended.timestamp() if open_period.date_ended else "open"
        cache_key = f"slack-work-object:investigation-chart:{notebook.id}:{open_period.id}:{ended}"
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
            size=CHART_SIZE,
        )
        cache.set(
            cache_key,
            chart_url,
            timeout=CLOSED_CHART_TTL if open_period.date_ended else OPEN_CHART_TTL,
        )
        return chart_url
    except Exception as e:
        # A missing chart shouldn't stop the rest of the Work Object from rendering.
        sentry_sdk.capture_exception(e)
        return None


def build_investigation_entity(
    *,
    notebook: Notebook,
    integration: Integration | RpcIntegration,
    app_unfurl_url: str | None = None,
) -> EntityMetadata:
    """
    The Work Object for a v2 investigation. Unfurls pass the shared link as `app_unfurl_url`;
    messages that carry or update the Work Object leave it out.
    """
    binding, run = _latest_workflow(notebook)
    next_step = get_next_step(binding=binding)
    monitor = (notebook.source.get("snapshot") or {}).get("monitor") or {}
    # Viewer rows outlive org membership, so drop people who have left the org.
    viewers = notebook.seen_by.filter(
        user_id__in=OrganizationMember.objects.filter(
            organization_id=notebook.organization_id
        ).values("user_id")
    ).order_by("-last_seen")
    return build_entity(
        organization=notebook.organization,
        object_id=str(notebook.id),
        link_type=SlackWorkObjectLink.INVESTIGATION,
        entity_type="slack#/entities/incident",
        display_type="Investigation",
        url=notebook.get_absolute_url(),
        app_unfurl_url=app_unfurl_url,
        title=notebook.title,
        last_modified=max(notebook.date_updated, run.date_updated)
        if run
        else notebook.date_updated,
        fields=IncidentEntityFields(
            status=EntityStringField(value=get_status(notebook=notebook, run=run))
        ),
        custom_fields=[
            # Slack labels the standard description field, so the summary is a custom field.
            text_field(key="summary", label="", value=notebook.summary),
            # Only breached metrics notebooks get a chart; the field is left out for the rest.
            image_field(
                key="chart",
                # Slack doesn't show image labels, but they're the image's alt text.
                label=monitor.get("name") or "Breached metric",
                image_url=get_breached_metric_chart(notebook),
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
                    user_ids=list(viewers.values_list("user_id", flat=True)),
                ),
            ),
        ],
        display_order=["summary", "chart", "next_step", "status", "participants"],
    )
