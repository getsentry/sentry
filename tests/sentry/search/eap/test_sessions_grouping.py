"""Grouping sessions by an attribute counts each session once, under its last value of it.

Snuba is mocked. The two-step fallback (option `sessions-v2.query.two-step-fallback`) has its
first step's RPC replaced by per-session rows; the last-state path is checked on the request it
builds.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from sentry.search.eap.sessions.grouping import (
    PAGE_SIZE,
    plan_aggregate,
    plan_session_grouping,
)
from sentry.search.eap.sessions.state import FALLBACK_OPTION
from sentry.search.eap.types import EAPResponse, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.sessions_rpc import Sessions
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options

HEALTH = [
    "count_unique(session.id)",
    "count_unique(user.id)",
    "healthy_rate()",
    "crash_free_rate()",
    "healthy_user_rate()",
    "crash_free_user_rate()",
]


def session(
    session_id: str,
    client: str | None,
    *,
    healthy: float = 1.0,
    crash_free: float = 1.0,
    users: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "session.id": session_id,
        "last(mcp.client.name,session.sequence)": client,
        "last(os.name,session.sequence)": client,
        "last(flags.new_checkout,session.sequence)": client,
        "count()": 2.0,
        "collect_unique(user.id)": users or [],
        "healthy_rate()": healthy,
        "crash_free_rate()": crash_free,
    }


class SessionGroupingTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        fallback = override_options({FALLBACK_OPTION: True})
        fallback.__enter__()
        self.addCleanup(fallback.__exit__, None, None, None)
        self.params = SnubaParams(
            start=datetime.now(UTC) - timedelta(days=7),
            end=datetime.now(UTC),
            organization=self.organization,
            projects=[self.project],
        )
        self.config = SearchResolverConfig()

    def run_grouped(
        self, sessions: list[dict[str, Any]], group_by: str, **kwargs: Any
    ) -> tuple[EAPResponse, list[Any]]:
        calls: list[Any] = []

        def fake(query: Any, debug: Any = False) -> dict[str, Any]:
            calls.append(query)
            page = sessions[query.offset : query.offset + query.limit]
            return {"data": page, "meta": {"fields": {}, "full_scan": True}, "confidence": []}

        with patch.object(Sessions, "_run_table_query", side_effect=fake):
            response = Sessions.run_table_query(
                params=self.params,
                query_string=kwargs.pop("query", "session.lifecycle:mcp"),
                selected_columns=[group_by, *HEALTH],
                orderby=kwargs.pop("orderby", ["-count_unique(session.id)"]),
                offset=kwargs.pop("offset", 0),
                limit=kwargs.pop("limit", 10),
                referrer="test",
                config=self.config,
                **kwargs,
            )
        return response, calls

    def test_each_session_once_under_its_last_value(self) -> None:
        sessions = [
            session("a", "cursor", healthy=0.0, users=["u1"]),
            session("b", "cursor", users=["u1"]),
            session("c", "claude-code", users=["u2"]),
            session("d", "junior"),
        ]
        response, calls = self.run_grouped(sessions, "mcp.client.name")

        assert len(calls) == 1
        first_step = calls[0]
        assert "last(mcp.client.name,session.sequence)" in first_step.selected_columns
        assert "session.id" in first_step.selected_columns
        assert first_step.sampling_mode == "HIGHEST_ACCURACY"
        assert first_step.resolver.config.disable_aggregate_extrapolation

        rows = {row["mcp.client.name"]: row for row in response["data"]}
        assert set(rows) == {"cursor", "claude-code", "junior"}
        assert None not in rows
        assert sum(row["count_unique(session.id)"] for row in rows.values()) == len(sessions)
        cursor = rows["cursor"]
        assert cursor["count_unique(session.id)"] == 2
        assert cursor["count_unique(user.id)"] == 1
        assert cursor["healthy_rate()"] == 0.5
        assert cursor["healthy_user_rate()"] == 0.0
        assert cursor["crash_free_user_rate()"] == 1.0
        assert rows["junior"]["healthy_user_rate()"] is None
        assert response["data"][0]["mcp.client.name"] == "cursor"
        assert response["meta"]["fields"]["count_unique(session.id)"] == "integer"

    def test_sessions_that_never_had_the_value_are_one_null_group(self) -> None:
        sessions = [session("a", "Linux"), session("b", None), session("c", None)]
        response, _ = self.run_grouped(sessions, "os.name", query="")
        rows = {row["os.name"]: row["count_unique(session.id)"] for row in response["data"]}
        assert rows == {None: 2, "Linux": 1}

    def test_flags_group_by_last_value(self) -> None:
        sessions = [session("a", "true"), session("b", "false"), session("c", "false")]
        response, calls = self.run_grouped(sessions, "flags.new_checkout", query="")
        assert "last(flags.new_checkout,session.sequence)" in calls[0].selected_columns
        assert [row["flags.new_checkout"] for row in response["data"]] == ["false", "true"]

    def test_pages_through_every_session_then_applies_the_limit(self) -> None:
        sessions = [session(str(i), "cursor" if i % 2 else "junior") for i in range(PAGE_SIZE + 3)]
        response, calls = self.run_grouped(sessions, "mcp.client.name", limit=1)
        assert [call.offset for call in calls] == [0, PAGE_SIZE]
        assert len(response["data"]) == 1
        assert response["data"][0]["count_unique(session.id)"] == (PAGE_SIZE + 3) // 2 + 1

    def test_flex_time_answers_one_page(self) -> None:
        response, _ = self.run_grouped(
            [session("a", "cursor")],
            "mcp.client.name",
            sampling_mode="HIGHEST_ACCURACY_FLEX_TIME",
        )
        assert response["page_token"].end_pagination

    def test_queries_it_leaves_alone(self) -> None:
        resolver = Sessions.get_resolver(self.params, self.config)
        # No aggregate, a row-level key, an equation, or an aggregate it can't combine.
        assert plan_session_grouping(resolver, "", ["os.name"], None) is None
        assert plan_session_grouping(resolver, "", ["session.id", "count()"], None) is None
        assert plan_session_grouping(resolver, "", ["os.name", "count()"], ["count() * 2"]) is None
        assert (
            plan_session_grouping(resolver, "", ["os.name", "p95(session.duration)"], None) is None
        )
        assert plan_session_grouping(resolver, "", ["count_unique(session.id)"], None) is None

    def test_ungrouped_query_runs_as_is(self) -> None:
        with patch.object(Sessions, "_run_table_query", return_value={"data": []}) as run:
            Sessions.run_table_query(
                params=self.params,
                query_string="",
                selected_columns=["count_unique(session.id)"],
                orderby=None,
                offset=0,
                limit=1,
                referrer="test",
                config=self.config,
            )
        assert run.call_count == 1
        assert run.call_args.args[0].selected_columns == ["count_unique(session.id)"]

    def test_plan_aggregate(self) -> None:
        rows = [
            {"count()": 2.0, "max(session.errors)": 1.0, "sum(session.duration)": 3.0},
            {"count()": 3.0, "max(session.errors)": 4.0, "sum(session.duration)": 5.0},
        ]
        count = plan_aggregate("count()")
        assert count is not None and count.combine(rows) == 5.0
        errors = plan_aggregate("max(session.errors)")
        assert errors is not None and errors.combine(rows) == 4.0
        crashed = plan_aggregate("count_unique_if(`session.status:crashed`,session.id)")
        assert crashed is not None
        assert crashed.columns == ("count_unique_if(`session.status:crashed`,session.id)",)
        users = plan_aggregate("count_unique(user.id)")
        assert users is not None and users.columns == ("collect_unique(user.id)",)
        assert plan_aggregate("p95(session.duration)") is None

    def test_classifier_rate_is_matched_over_classified_sessions(self) -> None:
        rate = plan_aggregate("classifier_rate(agent_not_helpful)")
        assert rate is not None
        matched, looked_at = rate.columns
        assert matched == "count_unique_if(`classifier.agent_not_helpful:true`,session.id)"
        assert looked_at == "count_unique_if(`has:classifier.agent_not_helpful`,session.id)"
        rows = [
            {matched: 1.0, looked_at: 1.0},
            {matched: 0.0, looked_at: 1.0},
            # A session with no conversation doesn't count.
            {matched: 0.0, looked_at: 0.0},
            {matched: 0.0, looked_at: 1.0},
        ]
        assert rate.combine(rows) == 1 / 3
        assert rate.combine([]) == 0.0
