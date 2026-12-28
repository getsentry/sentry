"""The Explore `sessions` dataset, resolved to RPC requests without running them."""

from datetime import UTC, datetime, timedelta
from typing import Any

from google.protobuf.json_format import MessageToDict
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType

from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba import rpc_dataset_common
from sentry.snuba.sessions_rpc import Sessions
from sentry.testutils.cases import TestCase

# Rows of individual sessions, classifier verdicts about them and agent session summaries; never
# Relay's bucket rows.
SESSION_ROWS = {
    "orFilter": {
        "filters": [
            {"existsFilter": {"key": {"type": "TYPE_STRING", "name": "session.status"}}},
            {"existsFilter": {"key": {"type": "TYPE_STRING", "name": "classifier.name"}}},
            {"existsFilter": {"key": {"type": "TYPE_STRING", "name": "agent.summary"}}},
        ]
    }
}


class SessionsDatasetTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.params = SnubaParams(
            start=datetime.now(UTC) - timedelta(days=1),
            end=datetime.now(UTC),
            organization=self.organization,
            projects=[self.project],
        )

    def request(self, query: str, columns: list[str]) -> dict[str, Any]:
        resolver = Sessions.get_resolver(
            self.params, SearchResolverConfig(disable_aggregate_extrapolation=True)
        )
        table = Sessions.get_table_rpc_request(
            rpc_dataset_common.TableQuery(
                query_string=query,
                selected_columns=columns,
                orderby=None,
                offset=0,
                limit=10,
                referrer="test",
                sampling_mode=None,
                resolver=resolver,
            )
        )
        return MessageToDict(table.rpc_request)

    def test_reads_session_rows_only(self) -> None:
        request = self.request("", ["count_unique(session.id)"])
        assert request["meta"]["traceItemType"] == "TRACE_ITEM_TYPE_USER_SESSION"
        assert request["filter"] == SESSION_ROWS
        aggregation = request["columns"][0]["aggregation"]
        assert aggregation["aggregate"] == "FUNCTION_UNIQ"
        assert aggregation["key"]["name"] == "sentry.session_id"

    def test_user_query_keeps_session_rows_filter(self) -> None:
        request = self.request("user.id:cust-1", ["count()"])
        filters = request["filter"]["andFilter"]["filters"]
        assert SESSION_ROWS in filters

    def test_typed_attributes(self) -> None:
        request = self.request(
            "session.errors:>0 session.duration:>60",
            ["max(session.errors)", "min(session.started)", "max(session.timestamp)"],
        )
        keys = {
            column["aggregation"]["key"]["name"]: column["aggregation"]["key"]["type"]
            for column in request["columns"]
        }
        assert keys == {
            "session.errors": "TYPE_INT",
            "session.started": "TYPE_DOUBLE",
            "sentry.timestamp": "TYPE_DOUBLE",
        }

    def test_health_formulas(self) -> None:
        request = self.request(
            "",
            [
                "healthy_rate()",
                "crash_free_rate()",
                "healthy_user_rate()",
                "marker_rate(`flags.new_checkout:true`)",
            ],
        )
        healthy, crash_free, healthy_users, marker = (
            column["formula"] for column in request["columns"]
        )
        assert healthy["op"] == "OP_SUBTRACT"
        unhealthy = healthy["right"]["formula"]
        assert unhealthy["op"] == "OP_DIVIDE"
        share = unhealthy["left"]["formula"]["left"]["conditionalAggregation"]
        assert share["aggregate"] == "FUNCTION_UNIQ"
        assert share["key"]["name"] == "sentry.session_id"
        statuses = share["filter"]["orFilter"]["filters"][0]["comparisonFilter"]
        assert statuses["value"]["valStrArray"]["values"] == [
            "errored",
            "crashed",
            "abnormal",
            "unhandled",
        ]
        crashed = crash_free["right"]["formula"]["left"]["formula"]["left"][
            "conditionalAggregation"
        ]["filter"]["comparisonFilter"]
        assert crashed["value"]["valStrArray"]["values"] == ["crashed"]
        user_share = healthy_users["right"]["formula"]["left"]["formula"]["left"][
            "conditionalAggregation"
        ]
        assert user_share["key"]["name"] == "user.id"
        marker_filter = marker["left"]["formula"]["left"]["conditionalAggregation"]["filter"]
        assert marker_filter["comparisonFilter"]["key"]["name"] == "flags.new_checkout"

    def test_latest_state(self) -> None:
        request = self.request("", ["session.id", "last(session.status,session.sequence)"])
        assert request["groupBy"] == [{"type": "TYPE_STRING", "name": "sentry.session_id"}]
        last = request["columns"][1]["aggregation"]
        assert last["aggregate"] == "FUNCTION_LAST"
        assert last["rankedBy"]["key"]["name"] == "session.sequence"

    def test_item_type(self) -> None:
        assert Sessions.DEFINITIONS.trace_item_type == TraceItemType.TRACE_ITEM_TYPE_USER_SESSION

    def test_classifier_shorthands(self) -> None:
        def where(query: str) -> dict[str, Any]:
            return self.request(query, ["count()"])["filter"]["andFilter"]["filters"][0]

        exists = {"existsFilter": {"key": {"type": "TYPE_STRING", "name": "classifier.name"}}}
        assert where("has:classifier.*") == exists
        assert where("!has:classifier.*") == {"notFilter": {"filters": [exists]}}

        def matched(op: str, value: str) -> dict[str, Any]:
            return {
                "comparisonFilter": {
                    "key": {"type": "TYPE_STRING", "name": "classifier.matched"},
                    "op": op,
                    "value": {"valStr": value},
                }
            }

        assert where("classifier.*:true") == matched("OP_EQUALS", "true")
        assert where("!classifier.*:true") == matched("OP_NOT_EQUALS", "true")
        assert where("classifier.any:false") == matched("OP_EQUALS", "false")
        assert where("classifier.user_frustrated:true") == {
            "comparisonFilter": {
                "key": {"type": "TYPE_STRING", "name": "classifier.user_frustrated"},
                "op": "OP_EQUALS",
                "value": {"valStr": "true"},
            }
        }

    def test_classifier_rate(self) -> None:
        request = self.request("", ["classifier_rate(agent_not_helpful)"])
        formula = request["columns"][0]["formula"]
        assert formula["op"] == "OP_DIVIDE"
        matched = formula["left"]["formula"]["left"]["conditionalAggregation"]
        assert matched["key"]["name"] == "sentry.session_id"
        assert matched["filter"]["comparisonFilter"]["key"]["name"] == (
            "classifier.agent_not_helpful"
        )
        looked_at = formula["right"]["conditionalAggregation"]["filter"]
        assert looked_at == {
            "existsFilter": {"key": {"type": "TYPE_STRING", "name": "classifier.agent_not_helpful"}}
        }
