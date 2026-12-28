"""Unit tests of the AI agent health pack: the span summary is pure, and enabling and disabling
only touch Postgres. Nothing here reads Snuba."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from sentry.models.dashboard import Dashboard
from sentry.models.dashboard_widget import DashboardWidgetQuery, DashboardWidgetTypes
from sentry.sessions_v2 import agent_pack
from sentry.sessions_v2.models import HealthMarker
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.workflow_engine.models import Detector


def tool(name: str, ok: bool = True, args: str = "{}", duration: float = 100.0) -> dict[str, Any]:
    return {
        "gen_ai.operation.type": "tool",
        "gen_ai.tool.name": name,
        "gen_ai.tool.call.arguments": args,
        "span.status": "ok" if ok else "error",
        "span.duration": duration,
    }


def llm(model: str, tokens: float, cost: float) -> dict[str, Any]:
    return {
        "gen_ai.operation.type": "ai_client",
        "gen_ai.request.model": model,
        "tags[gen_ai.usage.input_tokens,number]": tokens * 0.8,
        "tags[gen_ai.usage.output_tokens,number]": tokens * 0.2,
        "tags[gen_ai.usage.total_tokens,number]": tokens,
        "tags[gen_ai.cost.total_tokens,number]": cost,
        "gen_ai.conversation.id": "conv-1",
    }


class SummarizeSpansTest(TestCase):
    def test_tools_loops_retries_tokens_and_cost(self) -> None:
        summary = agent_pack.summarize_spans(
            [
                llm("gpt-4.1", 1000, 0.01),
                tool("search", ok=False, args='{"q": 1}'),
                tool("search", args='{"q": 1}'),
                tool("search", args='{"q": 1}', duration=900.0),
                tool("read_file"),
                llm("claude-sonnet-4-5", 500, 0.02),
                llm("claude-sonnet-4-5", 500, 0.02),
            ]
        )
        attributes = summary.attributes()
        assert attributes["agent.tool_calls"] == 4
        assert attributes["agent.tool_errors"] == 1
        assert attributes["agent.tool_error_rate"] == 0.25
        assert attributes["agent.tool_max_repeats"] == 3
        # Only the call right after the failed one is a retry.
        assert attributes["agent.tool_retries"] == 1
        assert attributes["agent.tool_duration_max"] == 900.0
        assert attributes["agent.tool_duration_avg"] == 300.0
        assert attributes["agent.llm_calls"] == 3
        assert attributes["agent.total_tokens"] == 2000
        assert attributes["agent.cost"] == 0.05
        assert attributes["agent.tools"] == "search,read_file"
        assert attributes["gen_ai.request.model"] == "claude-sonnet-4-5"
        assert attributes["agent.model"] == "claude-sonnet-4-5"
        assert attributes["gen_ai.conversation.id"] == "conv-1"

    def test_mcp_tool_calls(self) -> None:
        summary = agent_pack.summarize_spans(
            [
                {"span.op": "mcp.server", "mcp.method.name": "initialize", "span.status": "ok"},
                {
                    "span.op": "mcp.server",
                    "mcp.method.name": "tools/call",
                    "mcp.tool.name": "search_sessions",
                    "span.status": "error",
                },
            ]
        )
        assert summary.tool_calls == 1
        assert summary.tool_errors == 1
        assert summary.tools["search_sessions"] == 1
        assert summary.llm_calls == 0


class SelectQuietSessionsTest(TestCase):
    @patch("sentry.sessions_v2.agent_pack.Spans.run_table_query")
    def test_backfill_reads_every_page(self, run_table_query: MagicMock) -> None:
        expected = [f"session-{i}" for i in range(1895)]
        pages = [
            [{"session.id": session_id} for session_id in expected[:500]],
            [{"session.id": session_id} for session_id in expected[500:1000]],
            [{"session.id": session_id} for session_id in expected[1000:1500]],
            [{"session.id": session_id} for session_id in expected[1500:]],
        ]
        run_table_query.side_effect = [{"data": page} for page in pages]
        start = datetime(2000, 1, 1, tzinfo=UTC)

        ids = agent_pack.select_all_quiet_sessions(self.project, start, start + timedelta(days=8))

        assert ids == expected
        assert [call.kwargs["offset"] for call in run_table_query.call_args_list] == [
            0,
            500,
            1000,
            1500,
        ]
        assert run_table_query.call_args_list[0].kwargs["orderby"] == [
            "-max(timestamp)",
            "session.id",
        ]


class EnablePackTest(TestCase):
    def test_enable_then_disable(self) -> None:
        state = agent_pack.enable_pack(self.project, self.user.id)
        assert state["enabled"]
        assert HealthMarker.objects.filter(id__in=state["markers"]).count() == len(
            agent_pack.PRESET_MARKERS
        )
        assert len(state["classifiers"]) == len(agent_pack.PRESET_CLASSIFIERS)
        assert Detector.objects.filter(id__in=state["detectors"], project=self.project).count() == 4
        by_model = Detector.objects.get(
            id__in=state["detectors"], name="Healthy agent sessions by model: anomaly"
        )
        assert by_model.config["group_by"] == "agent.model"
        dashboard_id = state["dashboard"]
        assert dashboard_id is not None
        dashboard = Dashboard.objects.get(id=dashboard_id)
        assert dashboard.dashboardwidget_set.count() == len(agent_pack.DASHBOARD_WIDGETS) + len(
            agent_pack.SESSION_DASHBOARD_WIDGETS
        )
        session_widgets = dashboard.dashboardwidget_set.filter(
            widget_type=DashboardWidgetTypes.SESSIONS
        )
        assert sorted(
            query.aggregates[0]
            for query in DashboardWidgetQuery.objects.filter(widget__in=session_widgets)
        ) == sorted(
            [
                "classifier_rate(agent_not_helpful)",
                "classifier_rate(agent_not_helpful)",
                "healthy_rate()",
                "healthy_rate()",
            ]
        )

        # Enabling twice creates nothing more.
        assert agent_pack.enable_pack(self.project, self.user.id) == state

        assert agent_pack.disable_pack(self.project) == {"enabled": False}
        assert not HealthMarker.objects.filter(id__in=state["markers"]).exists()
        assert not TelemetryClassifier.objects.filter(id__in=state["classifiers"]).exists()
        assert not Dashboard.objects.filter(id=dashboard_id).exists()
        assert all(
            detector.status != 0 for detector in Detector.objects.filter(id__in=state["detectors"])
        )

    def test_keeps_a_persons_classifier(self) -> None:
        mine = TelemetryClassifier.objects.create(
            project=self.project,
            name="Agent not helpful",
            result_attribute="agent_not_helpful",
            dataset="conversation",
            filter_query="",
            prebuilt_classifier_key="conversation_user_frustration",
        )
        with CaptureQueriesContext(connection) as queries:
            state = agent_pack.enable_pack(self.project, self.user.id)
        classifier_lookups = [
            query["sql"]
            for query in queries.captured_queries
            if query["sql"].startswith("SELECT")
            and 'FROM "telemetry_classifiers_telemetryclassifier"' in query["sql"]
        ]
        assert len(classifier_lookups) == len(agent_pack.PRESET_CLASSIFIERS)
        assert all("ORDER BY" not in query for query in classifier_lookups)
        assert mine.id not in state["classifiers"]
        agent_pack.disable_pack(self.project)
        assert TelemetryClassifier.objects.filter(id=mine.id).exists()


class AgentHealthPackEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.url = reverse(
            "sentry-api-0-organization-agent-health-pack",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def test_without_feature(self) -> None:
        assert self.client.get(self.url).status_code == 404

    @with_feature("organizations:sessions-v2")
    def test_one_click(self) -> None:
        response = self.client.put(
            self.url, {"projectId": self.project.id, "enabled": True}, format="json"
        )
        assert response.status_code == 200, response.data
        assert response.data["enabled"] is True

        response = self.client.get(self.url, {"project": self.project.id})
        assert response.status_code == 200
        assert response.data["projects"][0]["enabled"] is True
        assert response.data["contents"]["markers"]

    @with_feature("organizations:sessions-v2")
    def test_other_orgs_project(self) -> None:
        other = self.create_project(organization=self.create_organization())
        response = self.client.put(
            self.url, {"projectId": other.id, "enabled": True}, format="json"
        )
        assert response.status_code == 403
