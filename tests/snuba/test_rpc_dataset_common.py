from datetime import timedelta
from typing import Any
from uuid import uuid4

from sentry.models.project import Project
from sentry.search.eap.types import AdditionalQueries, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.rpc_dataset_common import LimitBy, RPCBase
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.cases import (
    EnrichmentAttributesTestCase,
    SnubaTestCase,
    SpanTestCase,
    TestCase,
)
from sentry.testutils.helpers.datetime import before_now


class RPCTableLimitByTest(TestCase, SnubaTestCase, SpanTestCase):
    def test_limit_by_caps_rows_per_group(self) -> None:
        organization = self.create_organization()
        project = self.create_project(organization=organization)
        other_project = self.create_project(organization=organization)
        timestamp = before_now(minutes=15)

        def span(project: Project, op: str, offset: int) -> dict[str, Any]:
            return self.create_span(
                {"sentry_tags": {"op": op}},
                organization=organization,
                project=project,
                start_ts=timestamp + timedelta(seconds=offset),
            )

        self.store_spans(
            [
                span(project, "http.server", 0),
                span(project, "http.server", 1),
                span(project, "http.server", 2),
                span(project, "db", 3),
                span(project, "db", 4),
                span(project, "cache", 5),
                span(other_project, "queue", 6),
            ]
        )

        result = Spans.run_table_query(
            params=SnubaParams(
                start=timestamp - timedelta(minutes=1),
                end=timestamp + timedelta(minutes=1),
                projects=[project, other_project],
                organization=organization,
            ),
            query_string="",
            selected_columns=["project.id", "span.op", "count()"],
            orderby=["project.id", "-count()"],
            offset=0,
            limit=50,
            referrer="api.organization-events",
            config=SearchResolverConfig(auto_fields=True),
            limit_by=LimitBy(columns=["project.id"], limit=2),
        )

        rows = [(row["project.id"], row["span.op"], row["count()"]) for row in result["data"]]
        assert rows == [
            (project.id, "http.server", 3),
            (project.id, "db", 2),
            (other_project.id, "queue", 1),
        ]


class RPCEnrichmentCrossTraceTest(
    TestCase, SnubaTestCase, SpanTestCase, EnrichmentAttributesTestCase
):
    def query(self, rpc: type[RPCBase], query: str, column: str, **kwargs: Any) -> list[Any]:
        timestamp = before_now(minutes=1)
        result = rpc.run_table_query(
            params=SnubaParams(
                start=timestamp - timedelta(minutes=5),
                end=timestamp + timedelta(minutes=1),
                projects=[self.project],
                organization=self.organization,
            ),
            query_string=query,
            selected_columns=[column],
            orderby=None,
            offset=0,
            limit=10,
            referrer="api.organization-events",
            config=SearchResolverConfig(),
            **kwargs,
        )
        return [row[column] for row in result["data"]]

    def test_spans_filtered_by_enrichment_in_same_trace(self) -> None:
        trace_id = uuid4().hex
        self.store_spans(
            [
                self.create_span({"description": "flagged", "trace_id": trace_id}),
                self.create_span({"description": "other"}),
            ]
        )
        self.store_eap_items(
            [self.create_enrichment_attributes({"sentry.enrichment.x": 0.9}, trace_id=trace_id)]
        )

        enrichment = AdditionalQueries(enrichment=["tags[sentry.enrichment.x,number]:>=0.8"])
        assert self.query(Spans, "", "span.description", additional_queries=enrichment) == [
            "flagged"
        ]

    def test_enrichment_filtered_by_conversation_id(self) -> None:
        self.store_eap_items(
            [
                self.create_enrichment_attributes({}, conversation_id="conv-1"),
                self.create_enrichment_attributes({}, conversation_id="conv-2"),
            ]
        )

        column = "gen_ai.conversation.id"
        assert self.query(EnrichmentAttributes, f"{column}:conv-1", column) == ["conv-1"]
