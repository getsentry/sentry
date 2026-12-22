from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import urlencode

from django.utils import timezone

from sentry.charts.types import ChartType
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.integrations.slack.work_objects.investigations import (
    RUN_STATUSES,
    STATUS_COLORS,
    _anomaly_chart,
    build_alert_details,
    build_investigation_details,
    build_investigation_entity,
    get_breached_metric_query,
    get_investigation_chart,
    get_investigation_query_summary,
    get_investigation_trigger,
    get_monitor_link,
    get_notebook,
    get_query_url,
    get_status,
)
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.workflow_report import get_participants
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.notebooks.models.action_request import NotebookActionRequestState
from sentry.notebooks.models.notebook import Notebook, NotebookSourceType, NotebookStatus
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQuery
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test
from sentry.utils import json
from sentry.utils.snuba import SnubaTSResult

CHART_URL = "https://charts.example.com/breach.png"


def create_breached_metric_notebook(test: TestCase) -> tuple[Notebook, Any]:
    group = test.create_group(project=test.project, type=MetricIssue.type_id)
    open_period = GroupOpenPeriod.objects.get(group=group, date_ended__isnull=True)
    query = create_snuba_query(
        query_type=SnubaQuery.Type.ERROR,
        dataset=Dataset.Events,
        query="is:unresolved",
        aggregate="count()",
        time_window=timedelta(minutes=5),
        resolution=timedelta(minutes=1),
        environment=None,
    )
    subscription = create_snuba_subscription(
        project=test.project, subscription_type="incidents", snuba_query=query
    )
    detector = test.create_detector(
        project=test.project,
        type=MetricIssue.slug,
        name="Checkout errors",
        config={"detection_type": "static"},
    )
    data_source = test.create_data_source(
        organization=test.organization,
        source_id=str(subscription.id),
        type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
    )
    test.create_data_source_detector(data_source=data_source, detector=detector)
    notebook = test.create_notebook(
        organization=test.organization,
        title="Checkout errors breached",
        summary="Errors doubled after the deploy.",
        source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
        source_key=f"v2:metric_open_period:{group.id}:{open_period.id}",
        source_revision=1,
        source={
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
            "snapshot": {
                "monitor": {
                    "id": str(detector.id),
                    "name": "Checkout errors",
                    "aggregate": "count()",
                    "query": "is:unresolved",
                    "environment": "production",
                    "conditions": [
                        {"type": "gt", "comparison": 100, "result": 75},
                        {"type": "lte", "comparison": 100, "result": 0},
                    ],
                }
            },
            "highlightQuery": {
                "title": "Checkout errors",
                "projectId": str(test.project.id),
                "monitorId": str(detector.id),
                "start": "2026-12-09T10:00:00Z",
                "end": "2026-12-09T11:00:00Z",
                "snubaQuery": {
                    "dataset": Dataset.Events.value,
                    "aggregate": "count()",
                    "query": "is:unresolved",
                    "environment": "production",
                    "timeWindow": 300,
                },
            },
        },
    )
    return notebook, subscription


def tag_participants(test: TestCase, run: WorkflowRun, participants: list[dict[str, str]]) -> None:
    test.create_workflow_node_run(
        run,
        "participants",
        {"output_schema": "ParticipantsArtifact", "output": {"participants": participants}},
    )


@cell_silo_test
@with_feature("organizations:investigations")
class BuildInvestigationEntityTest(TestCase):
    def setUp(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.integration = self.create_slack_integration(self.organization, user=self.user)
        self.notebook = self.create_notebook(
            organization=self.organization,
            title="Checkout latency spike",
            summary="A deploy slowed checkout.",
            summary_description="Long, evidence-backed detail.",
        )

    def start_run(self, notebook: Notebook | None = None, status: str = "running") -> WorkflowRun:
        run = self.create_workflow_run(
            organization=self.organization, user=self.user, status=status
        )
        self.create_notebook_workflow_run(notebook or self.notebook, run)
        return run

    def build(self, app_unfurl_url: str | None = None) -> dict[str, Any]:
        # The JSON Slack receives.
        return build_investigation_entity(
            notebook=self.notebook, integration=self.integration, app_unfurl_url=app_unfurl_url
        ).to_dict()

    def payload(self) -> dict[str, Any]:
        return self.build()["entity_payload"]

    def tag(self, run: WorkflowRun, participants: list[dict[str, str]]) -> None:
        tag_participants(self, run, participants)

    def test_status_follows_the_latest_run(self) -> None:
        assert get_status(notebook=self.notebook, run=None) == "Draft"

        run = self.start_run()
        for status, expected in [
            ("pending", "Investigating"),
            ("running", "Investigating"),
            ("awaiting_input", "Needs Input"),
            ("succeeded", "Complete"),
            ("failed", "Failed"),
            ("cancelled", "Cancelled"),
        ]:
            run.update(checkpoint={**run.checkpoint, "status": status})
            assert get_status(notebook=self.notebook, run=run) == expected

        self.notebook.update(status=NotebookStatus.ARCHIVED)
        assert get_status(notebook=self.notebook, run=run) == "Archived"

    def test_entity(self) -> None:
        run = self.start_run(status="succeeded")
        binding = self.notebook.notebookworkflowrun_set.get()
        self.create_notebook_action_request(
            self.notebook, workflow_run=binding, primary=True, title="Filter out synthetic tests"
        )
        self.tag(run, [{"name": "Helly R.", "email": self.user.email}])
        shared_url = f"{self.notebook.get_absolute_url()}?tab=report"

        assert self.build(shared_url) == {
            "app_unfurl_url": shared_url,
            "url": self.notebook.get_absolute_url(),
            "external_ref": {
                "id": f"{self.organization.id}:{self.notebook.id}",
                "type": "investigation",
            },
            "entity_type": "slack#/entities/incident",
            "entity_payload": {
                "attributes": {
                    "title": {"text": "Checkout latency spike"},
                    "display_type": "Investigation",
                    "product_name": "Sentry",
                    "metadata_last_modified": int(
                        max(run.date_updated, self.notebook.date_updated).timestamp()
                    ),
                },
                "fields": {"status": {"value": "Complete", "tag_color": "blue"}},
                "custom_fields": [
                    {
                        "key": "summary",
                        "label": "",
                        "type": "string",
                        "long": True,
                        "value": "A deploy slowed checkout.",
                    },
                    {
                        "key": "next_step",
                        "label": "Next step",
                        "type": "string",
                        "long": True,
                        "value": "Filter out synthetic tests",
                    },
                    {
                        "key": "participants",
                        "label": "Participants",
                        "type": "string",
                        "format": "markdown",
                        "value": "<@UXXXXXXX1>",
                    },
                ],
                "display_order": ["summary", "next_step", "status", "participants"],
                "actions": {
                    "primary_actions": [
                        {
                            "text": "Open in Sentry",
                            "action_id": "work_object_open_in_sentry",
                            "url": self.notebook.get_absolute_url(),
                        }
                    ]
                },
            },
        }

    def test_messages_leave_out_the_unfurl_url_and_refresh_button(self) -> None:
        entity = self.build()

        assert "app_unfurl_url" not in entity
        assert entity["url"] == self.notebook.get_absolute_url()
        assert entity["is_refreshable"] is False

    def test_unfurl_shows_the_live_primary_next_step_of_the_latest_run(self) -> None:
        self.start_run(status="succeeded")
        old_binding = self.notebook.notebookworkflowrun_set.get()
        self.start_run(status="succeeded")
        binding = self.notebook.notebookworkflowrun_set.order_by("-id").first()
        self.create_notebook_action_request(
            self.notebook, workflow_run=old_binding, key="old", primary=True, title="Old run"
        )
        self.create_notebook_action_request(
            self.notebook, workflow_run=binding, key="aside", title="Not primary"
        )
        self.create_notebook_action_request(
            self.notebook,
            workflow_run=binding,
            key="superseded",
            primary=True,
            state=NotebookActionRequestState.SUPERSEDED,
            title="Superseded",
        )
        url = self.notebook.get_absolute_url()
        assert "next_step" not in self.build(url)["entity_payload"]["display_order"]

        self.create_notebook_action_request(
            self.notebook, workflow_run=binding, key="current", primary=True, title="Roll back"
        )
        assert "next_step" not in self.payload()["display_order"]
        custom = {
            field["key"]: field for field in self.build(url)["entity_payload"]["custom_fields"]
        }
        assert custom["next_step"]["value"] == "Roll back"

    def test_participants_are_the_people_seer_found_in_the_latest_run(self) -> None:
        old_run = self.start_run(status="succeeded")
        self.tag(old_run, [{"name": "From an old run"}])
        run = self.start_run(status="succeeded")
        # Viewers aren't participants.
        self.create_notebook_seen(self.notebook, self.user, last_seen=timezone.now())
        assert "participants" not in self.payload()["display_order"]

        self.tag(
            run,
            [
                {"name": "Helly R."},
                {"name": "Viewer", "email": self.user.email},
                {"name": "Mark S."},
                {"name": "Irving B."},
            ],
        )
        participants = self.payload()["custom_fields"][-1]["value"]
        assert participants == "Helly R., <@UXXXXXXX1>, Mark S., +1 more"

    def test_malformed_participants_are_dropped(self) -> None:
        run = self.start_run(status="succeeded")
        self.create_workflow_node_run(
            run,
            "participants",
            {
                "output_schema": "ParticipantsArtifact",
                "output": {
                    "participants": [
                        {"name": "Helly R.", "email": None},
                        {"email": "nameless@example.com"},
                        "Mark S.",
                    ]
                },
            },
        )

        assert get_participants(run) == [{"name": "Helly R."}]

    def test_status_only(self) -> None:
        self.notebook.update(summary=None)
        payload = self.payload()

        assert payload["fields"] == {"status": {"value": "Draft", "tag_color": "gray"}}
        # slack_sdk leaves empty lists out of the payload.
        assert "custom_fields" not in payload
        assert payload["display_order"] == ["status"]

    def test_last_modified_follows_the_run(self) -> None:
        run = self.start_run()
        later = self.notebook.date_updated + timedelta(minutes=5)
        run.update(date_updated=later)

        assert self.payload()["attributes"]["metadata_last_modified"] == int(later.timestamp())

    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.is_enabled", return_value=True
    )
    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.generate_chart",
        return_value=CHART_URL,
    )
    @patch("sentry.integrations.slack.work_objects.investigations.Spans.run_timeseries_query")
    def test_detector_highlight_uses_one_cached_chart(
        self, get: MagicMock, render: MagicMock, enabled: MagicMock
    ) -> None:
        end = timezone.now().replace(second=0, microsecond=0)
        start = end - timedelta(hours=1)
        environment = self.create_environment(name="production")
        self.notebook.evidence_project_links.create(project=self.project)
        self.notebook.update(
            source={
                "highlightQuery": {
                    "projectId": str(self.project.id),
                    "title": "Failed requests",
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "incidentStart": (end - timedelta(minutes=5)).isoformat(),
                    "snubaQuery": {
                        "dataset": Dataset.EventsAnalyticsPlatform.value,
                        "query": "is_transaction:true",
                        "aggregate": "count()",
                        "timeWindow": 60,
                        "environment": "production",
                    },
                }
            }
        )
        get.return_value = SnubaTSResult(
            {"data": [{"time": start.timestamp(), "count()": 0}]}, start, end, 60
        )
        for _ in range(2):
            chart = next(
                field for field in self.payload()["custom_fields"] if field["key"] == "chart"
            )
            assert chart["image_url"] == CHART_URL
            assert chart["alt_text"] == "Failed requests"
        get.assert_called_once()
        params = get.call_args.kwargs["params"]
        assert params.project_ids == [self.project.id]
        assert params.environments == [environment]
        assert params.date_range == end - start
        assert render.call_args.args[1]["stats"]["data"][0] == (start.timestamp(), [{"count": 0}])
        assert render.call_args.args[0] == ChartType.SLACK_DISCOVER_TOTAL_PERIOD
        assert render.call_args.kwargs["size"] == {"width": 600, "height": 200}
        render.assert_called_once()

    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.is_enabled", return_value=True
    )
    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.generate_chart",
        return_value=CHART_URL,
    )
    @patch("sentry.integrations.slack.work_objects.investigations.Spans.run_timeseries_query")
    def test_detector_highlight_without_data_has_no_chart(
        self, get: MagicMock, render: MagicMock, enabled: MagicMock
    ) -> None:
        end = timezone.now().replace(second=0, microsecond=0)
        start = end - timedelta(hours=1)
        self.notebook.evidence_project_links.create(project=self.project)
        self.notebook.update(
            source={
                "highlightQuery": {
                    "projectId": str(self.project.id),
                    "title": "Failed requests",
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "snubaQuery": {
                        "dataset": Dataset.EventsAnalyticsPlatform.value,
                        "query": "is_transaction:true",
                        "aggregate": "count()",
                        "timeWindow": 60,
                        "environment": "",
                    },
                }
            }
        )
        get.return_value = SnubaTSResult(
            {"data": [{"time": start.timestamp(), "count()": None}]}, start, end, 60
        )

        assert get_investigation_chart(self.notebook) is None

        render.assert_not_called()

    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.generate_chart",
        return_value=CHART_URL,
    )
    @patch("sentry.snuba.errors.bulk_snuba_queries")
    def test_error_chart_only_queries_the_notebooks_evidence_project(
        self, fetch: MagicMock, render: MagicMock
    ) -> None:
        end = timezone.now().replace(second=0, microsecond=0)
        start = end - timedelta(hours=1)
        query = {
            "title": "Affected users",
            "projectId": str(self.project.id),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "snubaQuery": {
                "dataset": Dataset.Events.value,
                "aggregate": "count_unique(user)",
                "query": "issue.id:42",
                "timeWindow": 60,
                "environment": "",
            },
        }
        assert _anomaly_chart(self.notebook, query) is None
        fetch.assert_not_called()

        self.notebook.evidence_project_links.create(project=self.project)
        fetch.return_value = [
            {"data": [{"events.time": start.isoformat(), "count_unique_user": 3}], "meta": []}
        ]
        assert _anomaly_chart(self.notebook, query) == CHART_URL
        fetch.assert_called_once()
        assert render.call_args.args[1]["stats"]["data"][0] == (start.timestamp(), [{"count": 3}])

    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.is_enabled", return_value=True
    )
    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.generate_chart",
        return_value=CHART_URL,
    )
    @patch("sentry.integrations.slack.work_objects.investigations.Spans.run_timeseries_query")
    def test_anomaly_chart_has_one_size_on_the_card_and_in_the_details(
        self, get: MagicMock, render: MagicMock, enabled: MagicMock
    ) -> None:
        end = timezone.now().replace(second=0, microsecond=0)
        start = end - timedelta(hours=1)
        self.notebook.evidence_project_links.create(project=self.project)
        self.notebook.update(
            source={
                "highlightQuery": {
                    "projectId": str(self.project.id),
                    "title": "Failed requests",
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "snubaQuery": {
                        "dataset": Dataset.EventsAnalyticsPlatform.value,
                        "query": "is_transaction:true",
                        "aggregate": "count()",
                        "timeWindow": 60,
                        "environment": "",
                    },
                }
            }
        )
        get.return_value = SnubaTSResult(
            {"data": [{"time": start.timestamp(), "count()": 0}]}, start, end, 60
        )

        card_fields = {field["key"]: field for field in self.payload()["custom_fields"]}

        details = build_alert_details(notebook=self.notebook, integration=self.integration)

        details_fields = {
            field["key"]: field for field in details.to_dict()["entity_payload"]["custom_fields"]
        }

        assert card_fields["chart"]["image_url"] == CHART_URL
        assert details_fields["trigger_chart"]["image_url"] == CHART_URL
        render.assert_called_once()
        assert render.call_args.args[0] == ChartType.SLACK_DISCOVER_TOTAL_PERIOD
        assert render.call_args.kwargs["size"] == {"width": 600, "height": 200}
        assert "anomalyPeriod" not in render.call_args.args[1]

    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.is_enabled", return_value=True
    )
    @patch(
        "sentry.integrations.slack.work_objects.investigations.charts.generate_chart",
        return_value=CHART_URL,
    )
    @patch("sentry.integrations.slack.work_objects.investigations.Spans.run_timeseries_query")
    def test_anomaly_chart_shades_the_anomaly_period(
        self, get: MagicMock, render: MagicMock, enabled: MagicMock
    ) -> None:
        end = timezone.now().replace(second=0, microsecond=0)
        start = end - timedelta(hours=1)
        incident_start = end - timedelta(minutes=5)
        self.notebook.evidence_project_links.create(project=self.project)
        self.notebook.update(
            source={
                "highlightQuery": {
                    "projectId": str(self.project.id),
                    "title": "Failed requests",
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "incidentStart": incident_start.isoformat(),
                    "snubaQuery": {
                        "dataset": Dataset.EventsAnalyticsPlatform.value,
                        "query": "is_transaction:true",
                        "aggregate": "count()",
                        "timeWindow": 60,
                        "environment": "",
                    },
                }
            }
        )
        get.return_value = SnubaTSResult(
            {"data": [{"time": start.timestamp(), "count()": 0}]}, start, end, 60
        )

        assert get_investigation_chart(self.notebook) == CHART_URL

        assert render.call_args.args[1]["anomalyPeriod"] == {
            "start": int(incident_start.timestamp()),
            "end": int(end.timestamp()),
        }

    @patch("sentry.integrations.slack.work_objects.investigations.charts.is_enabled")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart",
        return_value=CHART_URL,
    )
    def test_breached_metric_chart_below_the_summary(
        self, mock_chart: MagicMock, mock_enabled: MagicMock
    ) -> None:
        mock_enabled.return_value = True
        self.notebook, subscription = create_breached_metric_notebook(self)

        payload = self.payload()

        assert payload["custom_fields"][1] == {
            "key": "chart",
            "label": "Checkout errors",
            "type": "slack#/types/image",
            "image_url": CHART_URL,
            "alt_text": "Checkout errors",
        }
        assert payload["display_order"] == ["summary", "chart", "status"]
        kwargs = mock_chart.call_args.kwargs
        assert kwargs["size"] == {"width": 600, "height": 200}
        assert kwargs["snuba_query"] == subscription.snuba_query
        assert kwargs["subscription"] == subscription
        assert kwargs["open_period_context"].id == int(self.notebook.source["ref"]["openPeriodId"])

    @patch("sentry.integrations.slack.work_objects.investigations.charts.is_enabled")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart",
        return_value=CHART_URL,
    )
    def test_breached_metric_chart_is_reused_until_the_breach_closes(
        self, mock_chart: MagicMock, mock_enabled: MagicMock
    ) -> None:
        mock_enabled.return_value = True
        self.notebook, _ = create_breached_metric_notebook(self)

        self.payload()
        self.payload()
        assert mock_chart.call_count == 1

        GroupOpenPeriod.objects.filter(id=self.notebook.source["ref"]["openPeriodId"]).update(
            date_ended=timezone.now()
        )
        self.payload()
        assert mock_chart.call_count == 2

    @patch("sentry.integrations.slack.work_objects.investigations.charts.is_enabled")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart",
        return_value=CHART_URL,
    )
    def test_breached_metric_chart_has_one_size_on_the_card_and_in_the_details(
        self, mock_chart: MagicMock, mock_enabled: MagicMock
    ) -> None:
        mock_enabled.return_value = True
        self.notebook, _ = create_breached_metric_notebook(self)

        self.payload()
        build_alert_details(notebook=self.notebook, integration=self.integration)

        mock_chart.assert_called_once()
        assert mock_chart.call_args.kwargs["size"] == {"width": 600, "height": 200}

    @patch("sentry.integrations.slack.work_objects.investigations.charts.is_enabled")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart",
        side_effect=Exception("chartcuterie is down"),
    )
    def test_breached_metric_without_a_chart(
        self, mock_chart: MagicMock, mock_enabled: MagicMock
    ) -> None:
        mock_enabled.return_value = True
        self.notebook, _ = create_breached_metric_notebook(self)

        assert "chart" not in self.payload()["display_order"]

    @patch("sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart")
    def test_no_chart_without_a_breach(self, mock_chart: MagicMock) -> None:
        assert "chart" not in self.payload()["display_order"]
        assert not mock_chart.called

    def test_get_notebook(self) -> None:
        assert (
            get_notebook(organization=self.organization, notebook_id=str(self.notebook.id))
            == self.notebook
        )
        assert get_notebook(organization=self.organization, notebook_id="abc") is None

    def test_get_notebook_requires_open_membership(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        assert (
            get_notebook(organization=self.organization, notebook_id=str(self.notebook.id)) is None
        )

    def test_get_notebook_rejects_notebooks_from_another_org(self) -> None:
        other = self.create_notebook(
            organization=self.create_organization(owner=self.user), title="Other"
        )

        assert get_notebook(organization=self.organization, notebook_id=str(other.id)) is None


def hypothesis_plan(statement: str, rationale: str) -> dict[str, Any]:
    return {"statement": statement, "rationale": rationale, "verificationSteps": []}


@cell_silo_test
@with_feature("organizations:investigations")
class BuildInvestigationDetailsTest(TestCase):
    def setUp(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.integration = self.create_slack_integration(self.organization, user=self.user)
        self.notebook = self.create_notebook(
            organization=self.organization,
            created_by=self.user,
            title="Checkout latency spike",
            summary="A deploy slowed checkout.",
            summary_description="Latency rose 4x right after release 1.2.",
        )

    def payload(self) -> dict[str, Any]:
        return build_investigation_details(
            notebook=self.notebook, integration=self.integration
        ).to_dict()["entity_payload"]

    def judge(self, run: WorkflowRun, plan: dict[str, Any], verdict: str, rationale: str) -> None:
        self.create_workflow_node_run(
            run,
            "judge",
            {
                "output_schema": "HypothesisJudgmentArtifact",
                "input": {"hypothesis": plan, "evidence": [], "checks": []},
                "output": {
                    "verdict": verdict,
                    "confidence": 0.8,
                    "rationale": rationale,
                    "supportingEvidenceIndexes": [],
                    "refutingEvidenceIndexes": [],
                },
            },
        )

    def test_details(self) -> None:
        run = self.create_workflow_run(
            organization=self.organization, user=self.user, status="succeeded"
        )
        binding = self.create_notebook_workflow_run(self.notebook, run)
        slow_query = hypothesis_plan("The release added a slow query", "p95 rose with it.")
        cache = hypothesis_plan("Cache misses", "The hit rate might have dropped.")
        bots = hypothesis_plan("Bot traffic", "Traffic might be synthetic.")
        region = hypothesis_plan("A slower payment region", "Latency may be regional.")
        self.create_workflow_node_run(
            run,
            "scan",
            {
                "output_schema": "BroadScanArtifact",
                "output": {"summary": "", "hypotheses": [slow_query, cache, bots, region]},
            },
        )
        self.judge(run, cache, "refuted", "Hit rate held steady.")
        self.judge(run, slow_query, "supported", "p95 tracks the deploy.")
        self.judge(run, bots, "inconclusive", "No user agent data.")
        self.create_notebook_action_request(
            self.notebook,
            workflow_run=binding,
            primary=True,
            title="Roll back release 1.2",
            rationale="It's the only change in the window.",
        )
        tag_participants(self, run, [{"name": "Helly R.", "email": self.user.email}])

        details = build_investigation_details(
            notebook=self.notebook, integration=self.integration
        ).to_dict()

        assert "app_unfurl_url" not in details
        assert "is_refreshable" not in details
        assert details["url"] == self.notebook.get_absolute_url()
        assert details["external_ref"] == {
            "id": f"{self.organization.id}:{self.notebook.id}",
            "type": "investigation",
        }
        assert details["entity_type"] == "slack#/entities/incident"
        payload = details["entity_payload"]
        assert payload["attributes"]["title"] == {"text": "Checkout latency spike"}
        assert payload["fields"] == {
            "status": {"value": "Complete", "tag_color": "blue"},
            "date_created": {"value": int(self.notebook.date_added.timestamp())},
            # The card's summary, not the longer summary description.
            "description": {"value": "A deploy slowed checkout.", "format": "markdown"},
        }
        custom = {field["key"]: field for field in payload["custom_fields"]}
        assert custom["next_step"]["value"] == "Roll back release 1.2"
        assert custom["next_step_rationale"]["value"] == "It's the only change in the window."
        # Only the hypothesis Seer supported shows; refuted, inconclusive and unjudged ones don't.
        assert (custom["hypothesis_1"]["label"], custom["hypothesis_1"]["value"]) == (
            "Hypothesis",
            "The release added a slow query\n\np95 tracks the deploy.",
        )
        assert "hypothesis_2" not in custom
        assert custom["source"] == {
            "key": "source",
            "label": "Origin",
            "type": "string",
            "value": "Manual",
            "tag_color": "gray",
        }
        assert custom["participants"]["value"] == "<@UXXXXXXX1>"
        assert payload["display_order"] == [
            "description",
            "status",
            "next_step",
            "next_step_rationale",
            "hypothesis_1",
            "source",
            "date_created",
            "participants",
        ]

    def test_draft(self) -> None:
        payload = self.payload()

        assert payload["fields"]["status"] == {"value": "Draft", "tag_color": "gray"}
        assert payload["display_order"] == ["description", "status", "source", "date_created"]
        self.notebook.update(summary=None)
        assert self.payload()["fields"]["description"] == {
            "value": "Latency rose 4x right after release 1.2.",
            "format": "markdown",
        }

    def test_every_status_has_a_color(self) -> None:
        assert {*RUN_STATUSES.values(), "Draft", "Archived"} <= STATUS_COLORS.keys()

    @patch("sentry.integrations.slack.work_objects.investigations.charts.is_enabled")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart",
        return_value=CHART_URL,
    )
    def test_breached_metric_chart(self, mock_chart: MagicMock, mock_enabled: MagicMock) -> None:
        mock_enabled.return_value = True
        self.notebook, _ = create_breached_metric_notebook(self)

        payload = self.payload()

        custom = {field["key"]: field for field in payload["custom_fields"]}
        assert custom["source"]["value"] == "Breached Metrics"
        # Slack hides image labels, so the trigger sits above the chart to describe it.
        org = self.organization
        # The link queries the chart's data, where it can be explored further.
        discover = org.absolute_url(
            f"/organizations/{org.slug}/discover/results/",
            query=urlencode(
                {
                    "project": self.project.id,
                    "environment": "production",
                    "start": "2026-12-09T10:00:00Z",
                    "end": "2026-12-09T11:00:00Z",
                    "query": "is:unresolved",
                    "dataset": "errors",
                    "queryDataset": "error-events",
                    "yAxis": "count()",
                    "field": "count()",
                }
            ),
        )
        assert custom["trigger"] == {
            "key": "trigger",
            "label": "Trigger",
            "type": "string",
            "format": "markdown",
            "value": "`count() > 100` where `is:unresolved` in `production` "
            f"([View in Sentry]({discover}))",
        }
        assert (
            custom["trigger_chart"]["label"],
            custom["trigger_chart"]["alt_text"],
            custom["trigger_chart"]["image_url"],
        ) == ("", "Checkout errors", CHART_URL)
        detector_id = self.notebook.source["snapshot"]["monitor"]["id"]
        monitor_url = org.absolute_url(f"/organizations/{org.slug}/monitors/{detector_id}/")
        assert custom["monitor"]["label"] == "Monitor"
        assert custom["monitor"]["value"] == f"[Checkout errors]({monitor_url})"
        # Below the hypotheses (none here), above the rest of the metadata.
        assert payload["display_order"] == [
            "description",
            "status",
            "trigger",
            "trigger_chart",
            "monitor",
            "source",
            "date_created",
        ]
        assert mock_chart.call_args.kwargs["size"] == {"width": 600, "height": 200}

    @patch("sentry.integrations.slack.work_objects.investigations.charts.is_enabled")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart",
        return_value=CHART_URL,
    )
    def test_query_summary(self, mock_chart: MagicMock, mock_enabled: MagicMock) -> None:
        mock_enabled.return_value = True
        self.notebook, _ = create_breached_metric_notebook(self)
        highlight = self.notebook.source["highlightQuery"]
        self.notebook.update(
            source={
                **self.notebook.source,
                "highlightQuery": {**highlight, "summary": "Unresolved errors."},
            }
        )

        payload = self.payload()
        custom = {field["key"]: field for field in payload["custom_fields"]}

        assert get_investigation_query_summary(self.notebook) == "Unresolved errors."
        assert custom["trigger"]["label"] == "Trigger"
        assert custom["trigger"]["format"] == "markdown"
        assert custom["trigger"]["value"].startswith("Unresolved errors.\n\n`count() > 100`")
        assert get_investigation_trigger(self.notebook) == custom["trigger"]["value"]
        assert payload["display_order"] == [
            "description",
            "status",
            "trigger",
            "trigger_chart",
            "monitor",
            "source",
            "date_created",
        ]

        self.notebook.source["highlightQuery"]["summary"] = "<!channel> errors"
        assert get_investigation_query_summary(self.notebook) == "&lt;!channel&gt; errors"

    @patch("sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart")
    def test_no_chart_without_a_breach(self, mock_chart: MagicMock) -> None:
        payload = self.payload()

        assert not {"trigger", "trigger_chart"} & set(payload["display_order"])
        assert not mock_chart.called

    def test_breached_metric_query(self) -> None:
        assert get_breached_metric_query({}) is None
        assert get_breached_metric_query({"aggregate": "p95(span.duration)"}) == (
            "`p95(span.duration)`"
        )
        assert (
            get_breached_metric_query({"aggregate": "count()", "environment": "development"})
            == "`count()` in `development`"
        )
        # The highest priority threshold is the one that breached.
        assert (
            get_breached_metric_query(
                {
                    "aggregate": "count()",
                    "conditions": [
                        {"type": "gte", "comparison": 50, "result": 50},
                        {"type": "gte", "comparison": 80, "result": 75},
                        {"type": "lt", "comparison": 80, "result": 0},
                    ],
                },
            )
            == "`count() ≥ 80`"
        )
        # Code spans show text as is; only a backtick, which would close one, is swapped.
        assert (
            get_breached_metric_query(
                {"aggregate": "count()", "query": "message:`<!channel>` & duration:>5"}
            )
            == "`count()` where `message:'<!channel>' & duration:>5`"
        )

    def test_monitor_link(self) -> None:
        assert get_monitor_link(self.notebook) is None
        self.notebook, _ = create_breached_metric_notebook(self)
        snapshot = self.notebook.source["snapshot"]
        snapshot["monitor"]["name"] = "Checkout [prod] <!channel> & more"
        self.notebook.update(source={**self.notebook.source, "snapshot": snapshot})

        org = self.organization
        url = org.absolute_url(f"/organizations/{org.slug}/monitors/{snapshot['monitor']['id']}/")
        # Brackets can't end the link text early, and the name can't mention anyone.
        assert get_monitor_link(self.notebook) == (
            f"[Checkout (prod) &lt;!channel&gt; &amp; more]({url})"
        )

    @patch(
        "sentry.integrations.slack.work_objects.investigations.get_investigation_chart",
        return_value=CHART_URL,
    )
    def test_anomaly_query(self, mock_chart: MagicMock) -> None:
        self.notebook.update(
            source={
                "highlightQuery": {
                    "projectId": str(self.project.id),
                    "title": "Database latency",
                    "start": "2026-12-09T10:00:00+00:00",
                    "end": "2026-12-09T11:00:00+00:00",
                    "snubaQuery": {
                        "dataset": Dataset.EventsAnalyticsPlatform.value,
                        "aggregate": "p95(span.duration)",
                        "query": 'span.category:db AND db.name:"orders"',
                        "environment": "production",
                        "timeWindow": 60,
                    },
                }
            }
        )

        custom = {field["key"]: field for field in self.payload()["custom_fields"]}

        org = self.organization
        explore = org.absolute_url(
            f"/organizations/{org.slug}/explore/traces/",
            query=urlencode(
                {
                    "project": self.project.id,
                    "environment": "production",
                    "start": "2026-12-09T10:00:00+00:00",
                    "end": "2026-12-09T11:00:00+00:00",
                    "query": 'span.category:db AND db.name:"orders"',
                    "visualize": json.dumps({"yAxes": ["p95(span.duration)"]}),
                }
            ),
        )
        assert custom["trigger"]["value"] == (
            '`p95(span.duration)` where `span.category:db AND db.name:"orders"` in `production` '
            f"([View in Sentry]({explore}))"
        )

    def test_query_url_for_errors(self) -> None:
        org = self.organization
        assert get_query_url({}, org) is None
        # No environment means events without one, which the query already filters for.
        url = get_query_url(
            {
                "projectId": "1",
                "snubaQuery": {
                    "dataset": Dataset.Events.value,
                    "aggregate": "count_unique(user)",
                    "query": "issue.id:42",
                    "environment": "",
                },
            },
            org,
        )
        assert url == org.absolute_url(
            f"/organizations/{org.slug}/discover/results/",
            query=urlencode(
                {
                    "project": "1",
                    "query": "issue.id:42",
                    "dataset": "errors",
                    "queryDataset": "error-events",
                    "yAxis": "count_unique(user)",
                    "field": "count_unique(user)",
                }
            ),
        )


@cell_silo_test
@with_feature("organizations:investigations")
class BuildAlertDetailsTest(TestCase):
    def setUp(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.integration = self.create_slack_integration(self.organization, user=self.user)
        self.notebook = self.create_notebook(
            organization=self.organization,
            created_by=self.user,
            title="Checkout latency spike",
            summary="A deploy slowed checkout.",
            summary_description="Latency rose 4x right after release 1.2.",
        )

    def payload(self) -> dict[str, Any]:
        return build_alert_details(notebook=self.notebook, integration=self.integration).to_dict()[
            "entity_payload"
        ]

    def test_details(self) -> None:
        run = self.create_workflow_run(
            organization=self.organization, user=self.user, status="succeeded"
        )
        binding = self.create_notebook_workflow_run(self.notebook, run)
        self.create_notebook_action_request(
            self.notebook,
            workflow_run=binding,
            key="add-index",
            title="Add an index",
            rationale="The query scans the table.",
        )
        self.create_notebook_action_request(
            self.notebook,
            workflow_run=binding,
            key="roll-back",
            primary=True,
            title="Roll back release 1.2",
            rationale="It's the only change in the window.",
        )
        self.create_notebook_action_request(
            self.notebook,
            workflow_run=binding,
            key="withdrawn",
            title="Restart the database",
            state=NotebookActionRequestState.WITHDRAWN,
        )
        tag_participants(self, run, [{"name": "Helly R.", "email": self.user.email}])

        details = build_alert_details(
            notebook=self.notebook, integration=self.integration
        ).to_dict()

        assert details["external_ref"] == {
            "id": f"{self.organization.id}:{self.notebook.id}",
            "type": "investigation",
        }
        payload = details["entity_payload"]
        assert payload["attributes"]["title"] == {"text": "Checkout latency spike"}
        assert payload["fields"] == {}
        custom = {field["key"]: field for field in payload["custom_fields"]}
        assert (custom["summary"]["label"], custom["summary"]["value"]) == (
            "Summary",
            "Latency rose 4x right after release 1.2.",
        )
        assert (custom["next_steps"]["label"], custom["next_steps"]["value"]) == (
            "Next steps",
            "• Roll back release 1.2\n• Add an index",
        )
        assert custom["participants"]["value"] == "<@UXXXXXXX1>"
        assert payload["display_order"] == ["summary", "next_steps", "participants"]

    def test_only_the_latest_next_steps_show(self) -> None:
        run = self.create_workflow_run(
            organization=self.organization, user=self.user, status="succeeded"
        )
        binding = self.create_notebook_workflow_run(self.notebook, run)
        self.create_notebook_action_request(
            self.notebook, workflow_run=binding, key="old", title="Old advice"
        )
        self.create_notebook_action_request(
            self.notebook,
            workflow_run=binding,
            producer_revision=1,
            key="new",
            title="New advice",
        )

        custom = {field["key"]: field for field in self.payload()["custom_fields"]}

        assert custom["next_steps"]["value"] == "• New advice"

    def test_draft(self) -> None:
        self.notebook.update(summary_description=None)

        payload = self.payload()

        (summary,) = payload["custom_fields"]
        assert summary["value"] == "A deploy slowed checkout."
        assert payload["display_order"] == ["summary"]

    @patch("sentry.integrations.slack.work_objects.investigations.charts.is_enabled")
    @patch(
        "sentry.integrations.slack.work_objects.investigations.build_metric_alert_chart",
        return_value=CHART_URL,
    )
    def test_breached_metric_chart(self, mock_chart: MagicMock, mock_enabled: MagicMock) -> None:
        mock_enabled.return_value = True
        self.notebook, _ = create_breached_metric_notebook(self)

        payload = self.payload()

        custom = {field["key"]: field for field in payload["custom_fields"]}
        assert (
            custom["trigger_chart"]["label"],
            custom["trigger_chart"]["alt_text"],
            custom["trigger_chart"]["image_url"],
        ) == ("", "Checkout errors", CHART_URL)
        assert custom["trigger"]["label"] == "Trigger"
        # The trigger keeps its query, a link to query the same data, and the monitor.
        assert custom["trigger"]["value"].startswith(
            "`count() > 100` where `is:unresolved` in `production` ([View in Sentry]("
        )
        detector_id = self.notebook.source["snapshot"]["monitor"]["id"]
        assert custom["monitor"]["value"] == get_monitor_link(self.notebook)
        assert f"/monitors/{detector_id}/" in custom["monitor"]["value"]
        assert payload["display_order"] == ["summary", "trigger", "trigger_chart", "monitor"]
        assert mock_chart.call_args.kwargs["size"] == {"width": 600, "height": 200}


@cell_silo_test
class GetNotebookAccessTest(TestCase):
    def test_requires_investigations(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        notebook = self.create_notebook(organization=self.organization, title="Spike")

        assert get_notebook(organization=self.organization, notebook_id=str(notebook.id)) is None
