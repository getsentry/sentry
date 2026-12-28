"""Unit tests of the sessions v2 reads, with the Snuba RPCs mocked: they never touch ClickHouse."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from sentry_protos.snuba.v1.endpoint_trace_items_pb2 import ExportTraceItemsResponse
from sentry_protos.snuba.v1.request_common_pb2 import PageToken, TraceItemType

from sentry.search.events.types import SnubaParams
from sentry.sessions_v2 import query
from sentry.sessions_v2.fixtures import FixtureSession, build_session_items
from sentry.testutils.cases import TestCase

SESSION_ID = "8333339f-5675-4f89-a9a0-1c935255ab58"


class SessionStatusTest(TestCase):
    def test_worst_status_wins(self) -> None:
        assert query.session_status(["ok", "crashed", "exited"], "exited") == "crashed"
        assert query.session_status(["ok", "abnormal"], "abnormal") == "abnormal"
        assert query.session_status(["ok", "exited"], "exited") == "exited"
        assert query.session_status([], None) == "ok"

    def test_healthy(self) -> None:
        assert query.is_healthy("exited", 0)
        assert query.is_healthy("ok", 0)
        assert not query.is_healthy("exited", 2)
        assert not query.is_healthy("crashed", 0)
        assert not query.is_healthy("abnormal", 0)

    def test_normalize_session_id(self) -> None:
        assert query.normalize_session_id(SESSION_ID.replace("-", "")) == SESSION_ID
        assert query.normalize_session_id("nope") is None

    def test_flag_keys_from_query(self) -> None:
        assert query.flag_keys_from_query(
            "flags.new_checkout:true !flags.beta:false release:1.0 (flags.x:1)"
        ) == ["beta", "new_checkout", "x"]


class SessionQueryTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = datetime.now(UTC)
        self.params = SnubaParams(
            start=self.now - timedelta(days=1),
            end=self.now,
            organization=self.organization,
            projects=[self.project],
        )


@patch("sentry.sessions_v2.query.fetch_session_marker_hits", return_value={})
@patch("sentry.sessions_v2.query.Spans.run_table_query")
@patch("sentry.sessions_v2.query.Occurrences.run_table_query")
@patch("sentry.sessions_v2.query.Sessions.run_table_query")
class FetchSessionsTest(SessionQueryTestCase):
    def test_fetch_session_ids_orders_and_normalizes(
        self,
        sessions: MagicMock,
        occurrences: MagicMock,
        spans: MagicMock,
        markers: MagicMock,
    ) -> None:
        sessions.return_value = {"data": [{"session.id": SESSION_ID.replace("-", "")}]}

        assert query.fetch_session_ids(self.params, "user.id:a", "-errors", 25, 10) == [SESSION_ID]
        kwargs = sessions.call_args.kwargs
        assert kwargs["query_string"] == "user.id:a"
        assert kwargs["orderby"] == ["-max(session.errors)", "session.id"]
        assert (kwargs["offset"], kwargs["limit"]) == (25, 10)

    def test_fetch_sessions(
        self,
        sessions: MagicMock,
        occurrences: MagicMock,
        spans: MagicMock,
        markers: MagicMock,
    ) -> None:
        other = str(uuid4())
        sessions.return_value = {
            "data": [
                {
                    "session.id": SESSION_ID.replace("-", ""),
                    "min(project_id)": self.project.id,
                    "last(session.status,session.sequence)": "exited",
                    "collect_unique(session.status)": ["ok", "crashed", "exited"],
                    "max(session.errors)": 2.0,
                    "min(session.started)": 1_700_000_000.0,
                    "max(session.timestamp)": 1_700_000_300.0,
                    "max(session.duration)": 300.0,
                    "last(release,session.sequence)": "shop@2.4.0",
                    "last(user.id,session.sequence)": "cust-4217",
                    "last(user.email,session.sequence)": "",
                    "last(flags.new_checkout,session.sequence)": "true",
                    "last(mcp.client.name,session.sequence)": "cursor",
                },
            ]
        }
        occurrences.return_value = {
            "data": [
                {"session.id": SESSION_ID, "group_id": 7, "count()": 2},
                {"session.id": SESSION_ID, "group_id": 3, "count()": 1},
            ]
        }
        spans.return_value = {
            "data": [
                {"sentry.session_id": SESSION_ID, "gen_ai.conversation.id": "thread-2"},
                {"sentry.session_id": SESSION_ID, "gen_ai.conversation.id": "thread-1"},
            ]
        }

        rows = query.fetch_sessions(self.params, [other, SESSION_ID], ["new_checkout"])

        assert len(rows) == 1
        row = rows[0]
        assert row["sessionId"] == SESSION_ID
        assert row["projectId"] == self.project.id
        assert row["status"] == "crashed"
        assert row["healthy"] is False
        assert row["errors"] == 2
        assert row["startedAt"] == "2023-11-14T22:13:20+00:00"
        assert row["lastSeenAt"] == "2023-11-14T22:18:20+00:00"
        assert row["duration"] == 300.0
        assert row["release"] == "shop@2.4.0"
        assert row["mcpClientName"] == "cursor"
        assert row["user"] == {"id": "cust-4217", "email": None, "username": None}
        assert row["flags"] == {"new_checkout": "true"}
        assert row["errorEventCount"] == 3
        assert row["issueIds"] == [3, 7]
        assert row["conversationIds"] == ["thread-1", "thread-2"]
        assert row["markers"] == []
        assert row["classifiers"] == []

        # The sessions, then their classifier verdicts.
        session_kwargs, verdict_kwargs = (call.kwargs for call in sessions.call_args_list)
        assert verdict_kwargs["query_string"] == f'session.id:"{SESSION_ID}" has:classifier.name'

        assert session_kwargs["query_string"] == f'session.id:["{other}", "{SESSION_ID}"]'
        assert "last(flags.new_checkout,session.sequence)" in session_kwargs["selected_columns"]
        assert occurrences.call_args.kwargs["query_string"].startswith("session.id:")

    def test_no_ids_no_queries(
        self,
        sessions: MagicMock,
        occurrences: MagicMock,
        spans: MagicMock,
        markers: MagicMock,
    ) -> None:
        assert query.fetch_sessions(self.params, []) == []
        sessions.assert_not_called()

    def test_errors_and_conversations_are_optional(
        self,
        sessions: MagicMock,
        occurrences: MagicMock,
        spans: MagicMock,
        markers: MagicMock,
    ) -> None:
        sessions.return_value = {
            "data": [
                {
                    "session.id": SESSION_ID,
                    "last(session.status,session.sequence)": "ok",
                    "collect_unique(session.status)": ["ok"],
                }
            ]
        }
        occurrences.side_effect = Exception("boom")
        spans.side_effect = Exception("boom")

        (row,) = query.fetch_sessions(self.params, [SESSION_ID])
        assert row["healthy"] is True
        assert row["user"] is None
        assert row["errorEventCount"] == 0
        assert row["conversationIds"] == []
        assert row["markers"] == []

    def test_markers(
        self,
        sessions: MagicMock,
        occurrences: MagicMock,
        spans: MagicMock,
        markers: MagicMock,
    ) -> None:
        other = str(uuid4())
        sessions.return_value = {
            "data": [
                {"session.id": SESSION_ID, "min(project_id)": self.project.id},
                {"session.id": other, "min(project_id)": self.project.id},
            ]
        }
        markers.return_value = {SESSION_ID: ["crashed", "classifier:user_frustrated"]}

        rows = query.fetch_sessions(self.params, [SESSION_ID, other])

        assert [row["markers"] for row in rows] == [["crashed", "classifier:user_frustrated"], []]
        assert markers.call_args.args[1:] == (
            [SESSION_ID, other],
            {SESSION_ID: self.project.id, other: self.project.id},
        )

    def test_markers_are_optional(
        self,
        sessions: MagicMock,
        occurrences: MagicMock,
        spans: MagicMock,
        markers: MagicMock,
    ) -> None:
        sessions.return_value = {"data": [{"session.id": SESSION_ID}]}
        markers.side_effect = Exception("boom")

        (row,) = query.fetch_sessions(self.params, [SESSION_ID])
        assert row["markers"] == []


@patch("sentry.sessions_v2.query.export_logs_rpc")
class FetchSessionTelemetryTest(SessionQueryTestCase):
    def items(self) -> list[Any]:
        session = FixtureSession(
            organization_id=self.organization.id,
            project_id=self.project.id,
            session_id=SESSION_ID,
            started=self.now - timedelta(hours=1),
            errors=1,
            attributes={"replay_id": "r" * 32},
        )
        rows = build_session_items(session)
        log = build_session_items(session)[1]
        log.item_type = TraceItemType.TRACE_ITEM_TYPE_LOG
        log.trace_id = "a" * 32
        log.attributes["sentry.body"].string_value = "payment failed"
        log.attributes["gen_ai.conversation.id"].string_value = "thread-1"
        error = build_session_items(session)[1]
        error.item_type = TraceItemType.TRACE_ITEM_TYPE_OCCURRENCE
        error.trace_id = "b" * 32
        error.attributes["group_id"].int_value = 7
        return [rows[2], error, rows[0], log, rows[1]]

    def test_merges_and_sorts(self, export: MagicMock) -> None:
        export.return_value = ExportTraceItemsResponse(
            trace_items=self.items(), page_token=PageToken(end_pagination=True)
        )

        telemetry = query.fetch_session_telemetry(self.params, SESSION_ID)

        request = export.call_args[0][0]
        assert request.meta.trace_item_type == TraceItemType.TRACE_ITEM_TYPE_UNSPECIFIED
        assert request.filter.comparison_filter.key.name == "sentry.session_id"
        assert list(request.filter.comparison_filter.value.val_str_array.values) == [SESSION_ID]
        assert export.call_count == 1

        timestamps = [item["timestamp"] for item in telemetry["items"]]
        assert timestamps == sorted(timestamps)
        assert telemetry["counts"] == {
            "session": 3,
            "span": 0,
            "log": 1,
            "metric": 0,
            "error": 1,
            "classifier": 0,
            "enrichment": 0,
        }
        assert telemetry["traceIds"] == ["a" * 32, "b" * 32]
        assert telemetry["conversationIds"] == ["thread-1"]
        assert telemetry["replayIds"] == ["r" * 32]
        assert telemetry["issueIds"] == [7]
        assert telemetry["truncated"] is False
        log = next(item for item in telemetry["items"] if item["kind"] == "log")
        assert log["summary"]["body"] == "payment failed"
        assert log["attributes"] is None

    def test_span_start_timestamp_precise_uses_seconds(self, export: MagicMock) -> None:
        span = self.items()[0]
        span.item_type = TraceItemType.TRACE_ITEM_TYPE_SPAN
        span.attributes["sentry.start_timestamp_precise"].double_value = 1721319572.616648
        export.return_value = ExportTraceItemsResponse(trace_items=[span])

        telemetry = query.fetch_session_telemetry(self.params, SESSION_ID, kinds=["span"])

        assert telemetry["items"][0]["timestamp"] == "2024-07-18T16:19:32.616648+00:00"

    def test_kinds_and_attributes(self, export: MagicMock) -> None:
        export.return_value = ExportTraceItemsResponse(trace_items=self.items())

        telemetry = query.fetch_session_telemetry(
            self.params, SESSION_ID, kinds=["error"], include_attributes=True
        )

        assert [item["kind"] for item in telemetry["items"]] == ["error"]
        assert telemetry["counts"] == {"error": 1}
        attributes = telemetry["items"][0]["attributes"]
        assert attributes is not None
        assert attributes["group_id"] == 7

    def test_pages_until_limit(self, export: MagicMock) -> None:
        items = self.items()
        more = PageToken(offset=1)
        export.side_effect = [
            ExportTraceItemsResponse(trace_items=items[:2], page_token=more),
            ExportTraceItemsResponse(trace_items=items[2:4], page_token=more),
        ]

        telemetry = query.fetch_session_telemetry(self.params, SESSION_ID, limit=4)

        assert export.call_count == 2
        assert export.call_args_list[1][0][0].page_token == more
        assert len(telemetry["items"]) == 4
        assert telemetry["truncated"] is True
