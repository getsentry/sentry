from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from django.urls import reverse

from sentry.ai_monitoring.constants import AI_CONVERSATIONS_FIELDS
from sentry.ai_monitoring.conversation_query import (
    compile_conversation_query,
    get_tree_lookup_span_filter,
)
from sentry.ai_monitoring.endpoints.organization_ai_conversations import (
    OrganizationAIConversationsEndpoint,
)
from sentry.ai_monitoring.serializers import OrganizationAIConversationsSerializer
from sentry.analytics.events.ai_conversation_tree_returned import AIConversationTreeReturnedEvent
from sentry.models.project import Project
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.cases import EnrichmentAttributesTestCase
from sentry.testutils.helpers import parse_link_header
from sentry.testutils.helpers.analytics import (
    assert_last_analytics_event,
    assert_not_analytics_event,
)
from sentry.testutils.helpers.datetime import before_now

from .test_organization_ai_conversations_base import (
    LLM_COST,
    LLM_INPUT_TOKENS,
    LLM_OUTPUT_TOKENS,
    LLM_TOKENS,
    BaseAIConversationsTestCase,
)

_TIME_SPAN_EXPRESSION = AI_CONVERSATIONS_FIELDS["conversation.timeSpan"][0]


class TestConversationSortSerializer:
    @pytest.mark.parametrize(
        "sort",
        [
            "conversation.age",
            "conversation.timeSpan",
            "conversation.generationDuration",
            "conversation.errors",
            "conversation.llmCalls",
            "conversation.messages",
            "conversation.toolCalls",
            "conversation.totalTokens",
            "conversation.inputTokens",
            "conversation.outputTokens",
            "conversation.totalCost",
            "conversation.toolErrors",
            "-conversation.conversationId",
        ],
    )
    def test_known_alias(self, sort: str) -> None:
        serializer = OrganizationAIConversationsSerializer(data={"sort": [sort]})
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["sort"] == [sort]

    @pytest.mark.parametrize(
        "sorts",
        [
            [],
            ["-conversation.age", "conversation.totalCost"],
            ["timestamp"],
            ["-timestamp"],
            ["sum(span.duration)"],
            [""],
            ["startTimestamp"],
            ["-endTimestamp"],
            ["start_timestamp"],
            ["end_timestamp"],
            ["min_precise_start_ts"],
            ["max_precise_finish_ts"],
        ],
    )
    def test_invalid_sort(self, sorts: list[str]) -> None:
        serializer = OrganizationAIConversationsSerializer(data={"sort": sorts})
        assert not serializer.is_valid()
        assert "sort" in serializer.errors

    def test_default(self) -> None:
        serializer = OrganizationAIConversationsSerializer(data={})
        assert serializer.is_valid(), serializer.errors
        assert serializer.validated_data["sort"] == ["-conversation.age"]


@patch(
    "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
    return_value={"data": []},
)
def test_hydration_uses_one_aggregate_query(run_table_query: MagicMock) -> None:
    result = OrganizationAIConversationsEndpoint()._get_conversations_data(
        snuba_params=SnubaParams(), conversation_ids=["conversation-a"]
    )

    assert result == []
    run_table_query.assert_called_once()
    query = run_table_query.call_args.kwargs
    assert query["config"].disable_aggregate_extrapolation is True
    assert "min(timestamp) as start_timestamp" in query["selected_columns"]
    assert "max(timestamp) as end_timestamp" in query["selected_columns"]
    assert f"{_TIME_SPAN_EXPRESSION} as time_span" in query["selected_columns"]
    assert query["orderby"] is None
    assert query["limit"] == 1


@pytest.mark.parametrize(
    "predicate",
    [
        'span.description:"hello, world"',
        'span.description:"sum(span.duration):>0"',
        r'span.description:"say \"hello\""',
        'gen_ai.tool.name:["search docs",calculator]',
        'span.description:"literal\\*"',
        "tags[custom,number]:>1.5",
        "tags[custom[*],array]:value",
        "timestamp:2023-06-01",
    ],
)
def test_group_filter_preserves_source_predicate(predicate: str) -> None:
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    compiled = compile_conversation_query(predicate, resolver)
    assert f"count_if(`{predicate}`,span.duration):>0" in compiled
    where, having, _ = resolver.resolve_query(compiled)
    assert having is not None
    assert where is not None
    assert "gen_ai.conversation.id" in str(where)
    assert "gen_ai.operation.type" in str(where)
    assert "custom" not in str(where)
    assert "raw_description" not in str(where)
    assert 'name: "sentry.project_id"' in str(having)


@pytest.mark.parametrize(
    "query",
    [
        "sum(gen_ai.cost.total_tokens):>10",
        "count():>0",
        "avg(span.duration):>2s",
        "min(span.duration):>2s",
        "failure_count():0",
        "!sum(span.duration):>2s",
        "conversation.totalCost:>10 OR (sum(span.duration):>2s)",
        "count_if(`gen_ai.tool.name:search`,span.duration):>0",
    ],
)
def test_group_filter_preserves_explicit_aggregates(query: str) -> None:
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    compiled = compile_conversation_query(query, resolver)
    _, having, _ = resolver.resolve_query(compiled)
    assert having is not None


@pytest.mark.parametrize("operator", ["=", "!=", ">", ">=", "<", "<="])
def test_alias_filter_preserves_eap_null_semantics(operator: str) -> None:
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    compiled = compile_conversation_query(f"conversation.totalCost:{operator}0", resolver)
    _, having, _ = resolver.resolve_query(compiled)
    _, expected, _ = resolver.resolve_query(
        f"sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.total_tokens):{operator}0"
    )
    assert having == expected


@pytest.mark.parametrize(
    "alias",
    [
        "conversation.timeSpan",
        "conversation.generationDuration",
        "conversation.errors",
        "conversation.llmCalls",
        "conversation.toolCalls",
        "conversation.totalTokens",
        "conversation.inputTokens",
        "conversation.outputTokens",
        "conversation.totalCost",
        "conversation.toolErrors",
    ],
)
def test_alias_filter(alias: str) -> None:
    resolver = Spans.get_resolver(
        SnubaParams(), SearchResolverConfig(fields_acl=FieldsACL(functions={"elapsed_if"}))
    )
    compiled = compile_conversation_query(f"{alias}:>0", resolver)
    _, having, _ = resolver.resolve_query(compiled)
    assert having is not None


def test_time_span_alias_uses_millisecond_units() -> None:
    resolver = Spans.get_resolver(
        SnubaParams(), SearchResolverConfig(fields_acl=FieldsACL(functions={"elapsed_if"}))
    )
    compiled = compile_conversation_query("conversation.timeSpan:>5s", resolver)
    _, having, _ = resolver.resolve_query(compiled)
    assert having is not None
    assert having.comparison_filter.val == 5


def test_messages_alias_matches_llm_calls() -> None:
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    assert compile_conversation_query(
        "conversation.messages:>0", resolver
    ) == compile_conversation_query("conversation.llmCalls:>0", resolver)


def test_group_filter_accepts_long_text() -> None:
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    compiled = compile_conversation_query("x" * 4097, resolver)
    _, having, _ = resolver.resolve_query(compiled)
    assert having is not None


def test_group_filter_compiles_exact_id_as_indexed_filter() -> None:
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    assert compile_conversation_query('gen_ai.conversation.id:"session:123"', resolver) == (
        "has:gen_ai.conversation.id has:gen_ai.operation.type AND "
        '(gen_ai.conversation.id:"session:123")'
    )


def test_group_filter_compiles_conversation_id_alias() -> None:
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    assert compile_conversation_query('conversation.conversationId:"session:123"', resolver) == (
        "has:gen_ai.conversation.id has:gen_ai.operation.type AND "
        '(count_if(`gen_ai.conversation.id:"session:123"`,span.duration):>0)'
    )


@pytest.mark.parametrize(
    ("query", "descendants"),
    [
        ('gen_ai.conversation.tree:"root~parent~*"', 'gen_ai.conversation.tree:"root~parent~*"'),
        (
            'gen_ai.conversation.tree:"root~parent~*" !gen_ai.conversation.tree:"root~parent~*~*"',
            'gen_ai.conversation.tree:"root~parent~*"',
        ),
        (
            'gen_ai.conversation.tree:"root~parent~*" AND !gen_ai.conversation.tree:"root~parent~*~*"',
            'gen_ai.conversation.tree:"root~parent~*"',
        ),
        (
            r'gen_ai.conversation.tree:"a\*\"\\b%7Ec~*"',
            r'gen_ai.conversation.tree:"a\*\"\\b%7Ec~*"',
        ),
    ],
)
@pytest.mark.parametrize("sort", ["conversation.conversationId", "-conversation.conversationId"])
def test_tree_lookup_span_filter(query: str, descendants: str, sort: str) -> None:
    span_filter = get_tree_lookup_span_filter(query, sort)
    assert span_filter == descendants
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    where, having, _ = resolver.resolve_query(
        f"{span_filter} {compile_conversation_query(query, resolver)}"
    )
    assert "gen_ai.conversation.tree" in str(where)
    assert "gen_ai.conversation.tree" in str(having)


@pytest.mark.parametrize(
    "query",
    [
        'gen_ai.conversation.tree:"root~*" gen_ai.tool.name:search',
        'gen_ai.conversation.tree:"root~*" OR gen_ai.conversation.tree:"other~*"',
        'gen_ai.conversation.tree:"root~*" !gen_ai.conversation.tree:"other~*~*"',
        '!gen_ai.conversation.tree:"root~*"',
        'gen_ai.conversation.tree:"*"',
        'gen_ai.conversation.tree:"root*~*"',
        "gen_ai.conversation.tree:root~*",
    ],
)
def test_tree_lookup_span_filter_ignores_other_queries(query: str) -> None:
    assert get_tree_lookup_span_filter(query, "conversation.conversationId") is None


@pytest.mark.parametrize(
    "sort",
    [
        "-conversation.totalCost",
        "conversation.errors",
        "-conversation.timeSpan",
        "-conversation.age",
        "max(timestamp)",
    ],
)
def test_tree_lookup_span_filter_ignores_sorts_by_span_values(sort: str) -> None:
    # Filtering spans first would leave spans without the tree out of the sorted value.
    assert get_tree_lookup_span_filter('gen_ai.conversation.tree:"root~*"', sort) is None


def test_group_filter_matches_tree_lookups_per_conversation() -> None:
    # The compiler itself never filters spans by the tree; classifier selection relies on it.
    query = 'gen_ai.conversation.tree:"root~*"'
    resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())
    where, _, _ = resolver.resolve_query(compile_conversation_query(query, resolver))
    assert "gen_ai.conversation.tree" not in str(where)


class OrganizationAIConversationsEndpointTest(
    BaseAIConversationsTestCase, EnrichmentAttributesTestCase
):
    view = "sentry-api-0-organization-ai-conversations"

    def test_agents_conversations_url(self) -> None:
        assert (
            reverse(
                "sentry-api-0-organization-agent-conversations",
                kwargs={"organization_id_or_slug": self.organization.slug},
            )
            == f"/api/0/organizations/{self.organization.slug}/agents/conversations/"
        )

    def do_request(self, query: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        query = query or {}

        return self.client.get(
            reverse(
                self.view,
                kwargs={"organization_id_or_slug": self.organization.slug},
            ),
            query,
            format="json",
            **kwargs,
        )

    def test_no_project(self) -> None:
        response = self.do_request()
        assert response.status_code == 404

    def test_rejects_time_range_older_than_30_days(self) -> None:
        now = before_now().replace(microsecond=0)
        cases = [
            ({"statsPeriod": "31d"}, "statsPeriod cannot be longer than 30 days"),
            ({"statsPeriod": "90d"}, "statsPeriod cannot be longer than 30 days"),
            ({"timeframe": "90d"}, "timeframe cannot be longer than 30 days"),
            (
                {"statsPeriodStart": "60d", "statsPeriodEnd": "40d"},
                "statsPeriodStart cannot be longer than 30 days",
            ),
            (
                {"start": (now - timedelta(days=31)).isoformat(), "end": now.isoformat()},
                "start time cannot be older than 30 days",
            ),
        ]
        for time_range, detail in cases:
            response = self.do_request({"project": [self.project.id], **time_range})
            assert response.status_code == 400, time_range
            assert response.data == {"detail": detail}, time_range

    def test_accepts_30_day_stats_period(self) -> None:
        response = self.do_request({"project": [self.project.id], "statsPeriod": "30d"})
        assert response.status_code == 200, response.data

    def test_default_range_is_30_days(self) -> None:
        # The test client adds a 29d statsPeriod to EAP requests; turn that off to hit the
        # API's 90d default.
        with (
            patch(
                "sentry.testutils.helpers.eap.apply_eap_default_stats_period",
                side_effect=lambda query, **kwargs: query,
            ),
            patch.object(Spans, "get_resolver", wraps=Spans.get_resolver) as get_resolver,
        ):
            response = self.do_request({"project": [self.project.id]})

        assert response.status_code == 200, response.data
        snuba_params = get_resolver.call_args.args[0]
        assert snuba_params.end - snuba_params.start <= timedelta(days=30)

    def test_no_conversations(self) -> None:
        """Test endpoint returns empty list when there are no spans with gen_ai.conversation.id"""
        now = before_now(days=10).replace(microsecond=0)

        span = self.create_span(
            {"description": "test", "sentry_tags": {"status": "ok"}},
            start_ts=now,
        )
        self.store_spans([span])

        query = {
            "project": [self.project.id],
            "start": now.isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200, response.data
        assert len(response.data) == 0

    def test_requires_operation_type(self) -> None:
        now = before_now(days=10).replace(microsecond=0)
        self.store_ai_span(conversation_id=uuid4().hex, timestamp=now)

        response = self.do_request(
            {
                "project": [self.project.id],
                "start": now.isoformat(),
                "end": (now + timedelta(hours=1)).isoformat(),
            }
        )

        assert response.status_code == 200, response.data
        assert response.data == []

    @patch(
        "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
        return_value={"data": []},
    )
    def test_sorting_default_candidate_query(self, run_table_query: MagicMock) -> None:
        response = self.do_request({"project": [self.project.id]})

        assert response.status_code == 200, response.data
        run_table_query.assert_called_once()
        query = run_table_query.call_args.kwargs
        assert query["selected_columns"] == ["gen_ai.conversation.id", "max(timestamp)"]
        assert query["orderby"] == ["-max(timestamp)", "gen_ai.conversation.id"]
        assert query["config"].disable_aggregate_extrapolation is True
        assert query["sampling_mode"] == "HIGHEST_ACCURACY"

    @patch(
        "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
        return_value={"data": []},
    )
    def test_exact_conversation_id_uses_indexed_filter(self, run_table_query: MagicMock) -> None:
        response = self.do_request(
            {
                "project": [self.project.id],
                "query": 'gen_ai.conversation.id:"conversation-a"',
            }
        )

        assert response.status_code == 200, response.data
        query = run_table_query.call_args.kwargs
        assert query["query_string"] == (
            "has:gen_ai.conversation.id has:gen_ai.operation.type AND "
            '(gen_ai.conversation.id:"conversation-a")'
        )

    @patch(
        "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
        return_value={"data": []},
    )
    def test_querying_preserves_requested_sampling_mode(self, run_table_query: MagicMock) -> None:
        for sampling_mode in ["NORMAL", "HIGHEST_ACCURACY", "HIGHEST_ACCURACY_FLEX_TIME"]:
            response = self.do_request(
                {"project": [self.project.id], "samplingMode": sampling_mode}
            )

            assert response.status_code == 200, response.data
            assert run_table_query.call_args.kwargs["sampling_mode"] == sampling_mode

    @patch(
        "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
        return_value={"data": []},
    )
    def test_sorting_cost_candidate_query(self, run_table_query: MagicMock) -> None:
        response = self.do_request(
            {
                "project": [self.project.id],
                "query": "gen_ai.tool.name:search",
                "sort": "-conversation.totalCost",
            }
        )

        assert response.status_code == 200, response.data
        query = run_table_query.call_args.kwargs
        assert query["selected_columns"] == [
            "gen_ai.conversation.id",
            "max(timestamp)",
            "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.total_tokens) as total_cost",
        ]
        assert query["orderby"] == ["-total_cost", "gen_ai.conversation.id"]
        assert query["query_string"] == (
            "has:gen_ai.conversation.id has:gen_ai.operation.type "
            "AND (count_if(`gen_ai.tool.name:search`,span.duration):>0)"
        )

    @patch(
        "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
        return_value={"data": []},
    )
    def test_sorting_time_span_candidate_query(self, run_table_query: MagicMock) -> None:
        response = self.do_request({"project": [self.project.id], "sort": "-conversation.timeSpan"})

        assert response.status_code == 200, response.data
        query = run_table_query.call_args.kwargs
        assert query["selected_columns"] == [
            "gen_ai.conversation.id",
            "max(timestamp)",
            f"{_TIME_SPAN_EXPRESSION} as time_span",
        ]
        assert query["orderby"] == ["-time_span", "gen_ai.conversation.id"]

    @patch(
        "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
        return_value={"data": []},
    )
    def test_sorting_conversation_id_candidate_query(self, run_table_query: MagicMock) -> None:
        response = self.do_request(
            {"project": [self.project.id], "sort": "-conversation.conversationId"}
        )

        assert response.status_code == 200, response.data
        query = run_table_query.call_args.kwargs
        assert query["selected_columns"] == ["gen_ai.conversation.id", "max(timestamp)"]
        assert query["orderby"] == ["-gen_ai.conversation.id"]

    def test_sorting_rejects_multiple_fields(self) -> None:
        response = self.do_request(
            {
                "project": [self.project.id],
                "sort": ["-conversation.totalCost", "conversation.age"],
            }
        )

        assert response.status_code == 400, response.data

    def test_sorting_known_aggregates(self) -> None:
        now = before_now(days=10).replace(microsecond=0)
        for operation_type in ["ai_client", "tool"]:
            self.store_ai_span(
                conversation_id="conversation-a",
                timestamp=now,
                operation_type=operation_type,
                cost=1,
                tokens=10,
            )
        for sort in AI_CONVERSATIONS_FIELDS:
            if not sort.startswith("conversation."):
                continue
            response = self.do_request(
                {
                    "project": [self.project.id],
                    "start": (now - timedelta(hours=1)).isoformat(),
                    "end": (now + timedelta(hours=1)).isoformat(),
                    "sort": sort,
                }
            )

            assert response.status_code == 200, (sort, response.data)
            assert [row["conversationId"] for row in response.data] == ["conversation-a"], sort

    def test_sorting_time_span_uses_elapsed_time(self) -> None:
        now = before_now(days=10).replace(microsecond=0)
        for conversation_id, elapsed_seconds in [
            ("conversation-a", 10),
            ("conversation-b", 5),
        ]:
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now,
                operation_type="ai_client",
            )
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now + timedelta(seconds=elapsed_seconds),
                operation_type="ai_client",
            )
        self.store_ai_span(
            conversation_id="conversation-b",
            timestamp=now + timedelta(seconds=2),
            operation_type="ai_client",
        )

        response = self.do_request(
            {
                "project": [self.project.id],
                "start": (now - timedelta(hours=1)).isoformat(),
                "end": (now + timedelta(hours=1)).isoformat(),
                "sort": "-conversation.timeSpan",
            }
        )

        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [
            "conversation-a",
            "conversation-b",
        ]
        assert [row["timeSpan"] for row in response.data] == [10000, 5000]

    def test_sorting_cost_pagination(self) -> None:
        now = before_now(days=10).replace(microsecond=0)
        for conversation_id, cost in [
            ("conversation-c", 5),
            ("conversation-b", 10),
            ("conversation-a", 10),
        ]:
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now,
                operation_type="ai_client",
                cost=cost,
            )
        # Aggregate multiple spans before pagination, not just the highest individual cost.
        self.store_ai_span(
            conversation_id="conversation-c",
            timestamp=now,
            operation_type="ai_client",
            cost=10,
        )
        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "sort": "-conversation.totalCost",
            "per_page": "2",
        }
        response = self.do_request(query)

        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [
            "conversation-c",
            "conversation-a",
        ]
        assert [row["totalCost"] for row in response.data] == [15, 10]
        links = parse_link_header(response.headers["Link"])
        next_link = next(link for link in links.values() if link["rel"] == "next")
        cursor = next_link["cursor"]
        assert cursor is not None
        query["cursor"] = cursor
        response = self.do_request(query)

        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == ["conversation-b"]

    def test_sorting_uses_whole_conversations_after_filtering(self) -> None:
        now = before_now(days=10).replace(microsecond=0)
        for conversation_id, tool_name, cost in [
            ("conversation-a", "search", 1),
            ("conversation-a", "calculator", 10),
            ("conversation-b", "search", 5),
        ]:
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now,
                operation_type="ai_client",
                tool_name=tool_name,
                cost=cost,
            )
        response = self.do_request(
            {
                "project": [self.project.id],
                "start": (now - timedelta(hours=1)).isoformat(),
                "end": (now + timedelta(hours=1)).isoformat(),
                "query": "gen_ai.tool.name:search",
                "sort": "conversation.totalCost",
            }
        )

        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [
            "conversation-b",
            "conversation-a",
        ]
        assert [row["totalCost"] for row in response.data] == [5, 11]

    def test_conversation_group_filters(self) -> None:
        cases = [
            ("gen_ai.agent.name:researcher gen_ai.tool.name:search", ["a"]),
            ("gen_ai.tool.name:search span.status:internal_error", ["a"]),
            ("gen_ai.tool.name:search gen_ai.tool.name:calculator", ["a"]),
            ("gen_ai.tool.name:[search,calculator]", ["a", "b"]),
            ("!gen_ai.tool.name:search", ["c"]),
            ("gen_ai.tool.name:!=search", ["c"]),
            ("!gen_ai.tool.name:[search,calculator]", ["c"]),
            ("has:gen_ai.tool.name", ["a", "b"]),
            ("!has:gen_ai.tool.name", ["c"]),
            ("conversation.totalCost:>10", ["a"]),
            ("sum(gen_ai.cost.total_tokens):>10", ["a"]),
            ("count_if(`gen_ai.tool.name:search`,span.duration):>0", ["a", "b"]),
            ('"conversation.totalCost":>10', ["a"]),
            ("conversation.totalCost:0", []),
            ("conversation.totalCost:<=0", []),
            ("conversation.totalCost:>=0", ["a", "b"]),
            ("!conversation.totalCost:>10", ["b"]),
            ("conversation.toolCalls:>1", ["a"]),
            ("conversation.errors:0", ["b", "c"]),
            ("conversation.timeSpan:>5s", ["a"]),
            ("conversation.timeSpan:>=0", ["a", "b", "c"]),
            ("conversation.generationDuration:0", []),
            ("span.duration:>2s", ["a"]),
            ("span.duration:<=2s", ["a", "b", "c"]),
            ("!span.duration:>2s", ["b", "c"]),
            ("gen_ai.usage.total_tokens:>15", ["a"]),
            ("gen_ai.conversation.id:b OR conversation.totalCost:>10", ["a", "b"]),
            ("!gen_ai.tool.name:search OR conversation.totalCost:>10", ["a", "c"]),
            (
                "gen_ai.agent.name:researcher AND "
                "(gen_ai.tool.name:search OR conversation.toolCalls:0)",
                ["a", "c"],
            ),
            ('span.description:"hello world"', ["a"]),
            ('"hello world"', ["a"]),
            ("span.description:hello*", ["a"]),
            ("span.description:non-ai-only", []),
            ("conversation.conversationId:a", ["a"]),
        ]
        now = before_now(days=1).replace(microsecond=0)
        self.store_ai_span(
            conversation_id="a",
            timestamp=now,
            operation_type="ai_client",
            agent_name="researcher",
            cost=6,
            tokens=10,
            description="hello world",
        )
        self.store_ai_span(
            conversation_id="a",
            timestamp=now + timedelta(seconds=6),
            operation_type="ai_client",
            cost=6,
            tokens=20,
        )
        self.store_spans(
            [
                self.create_span(
                    {
                        "ai_conversation_id": "a",
                        "data": {"gen_ai.operation.type": "tool", "gen_ai.tool.name": "search"},
                    },
                    start_ts=now,
                    duration=3000,
                )
            ]
        )
        self.store_ai_span(
            conversation_id="a",
            timestamp=now,
            operation_type="tool",
            tool_name="calculator",
            status="internal_error",
        )
        self.store_ai_span(
            conversation_id="b",
            timestamp=now,
            operation_type="ai_client",
            cost=2,
        )
        self.store_ai_span(
            conversation_id="b",
            timestamp=now,
            operation_type="tool",
            tool_name="search",
        )
        self.store_ai_span(
            conversation_id="c",
            timestamp=now,
            operation_type="agent",
            agent_name="researcher",
        )
        # Ignore spans without an AI operation even when they belong to an AI conversation.
        self.store_ai_span(
            conversation_id="c",
            timestamp=now,
            description="non-ai-only",
            tool_name="search",
            status="internal_error",
        )
        # Neither an out-of-window span nor a group without AI operations can match.
        self.store_ai_span(
            conversation_id="a",
            timestamp=now - timedelta(days=2),
            operation_type="ai_client",
            cost=100,
        )
        self.store_ai_span(conversation_id="not-ai", timestamp=now, tool_name="search", cost=100)
        for search, expected_ids in cases:
            response = self.do_request(
                {
                    "project": [self.project.id],
                    "start": (now - timedelta(hours=1)).isoformat(),
                    "end": (now + timedelta(hours=1)).isoformat(),
                    "query": search,
                    "sort": "conversation.conversationId",
                }
            )
            assert response.status_code == 200, (search, response.data)
            assert [row["conversationId"] for row in response.data] == expected_ids, search
            assert [row["totalCost"] for row in response.data] == [
                {"a": 12, "b": 2, "c": 0}[conv_id] for conv_id in expected_ids
            ], search

    def test_invalid_group_filter(self) -> None:
        for search in [
            "conversation.toolCalls:banana",
            "conversation.totalCost:NaN",
            "conversation.timeSpan:>oops",
            "conversation.totalCost:>10 OR",
            "AND conversation.toolCalls:1",
            "conversation.toolCalls:1 OR OR conversation.errors:0",
            "(gen_ai.tool.name:search",
            "collect_unique(trace):>0",
            'span.description:"literal ` backtick"',
            "has:conversation.totalCost",
            "!has:conversation.totalCost",
            "count_if(`(broken`,span.duration):>0",
            "(" * 21 + "gen_ai.tool.name:search" + ")" * 21,
        ]:
            response = self.do_request({"project": [self.project.id], "query": search})
            assert response.status_code == 400, (search, response.data)

    def test_single_conversation_single_trace(self) -> None:
        """Test a conversation with all spans in a single trace"""
        now = before_now(days=20).replace(microsecond=0)
        trace_id = uuid4().hex
        conversation_id = uuid4().hex

        first_messages = [{"role": "user", "content": "Hello, I need help"}]
        last_response_text = "Here is the final answer"

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=4),
            op="gen_ai.invoke_agent",
            operation_type="agent",
            description="Customer Support Agent",
            agent_name="Customer Support Agent",
            trace_id=trace_id,
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=3),
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            input_tokens=LLM_INPUT_TOKENS,
            output_tokens=LLM_OUTPUT_TOKENS,
            cost=LLM_COST,
            trace_id=trace_id,
            messages=first_messages,
            response_text="Let me help you with that",
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=2),
            op="gen_ai.execute_tool",
            operation_type="tool",
            trace_id=trace_id,
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.invoke_agent",
            operation_type="agent",
            description="Response Generator",
            agent_name="Response Generator",
            trace_id=trace_id,
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now,
            op="gen_ai.chat",
            status="internal_error",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            input_tokens=LLM_INPUT_TOKENS,
            output_tokens=LLM_OUTPUT_TOKENS,
            cost=LLM_COST,
            trace_id=trace_id,
            messages=[{"role": "user", "content": "Thanks"}],
            response_text=last_response_text,
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["conversationId"] == conversation_id
        assert conversation["errors"] == 1
        assert conversation["llmCalls"] == 2
        assert conversation["toolCalls"] == 1
        assert conversation["totalTokens"] == LLM_TOKENS * 2
        assert conversation["inputTokens"] == LLM_INPUT_TOKENS * 2
        assert conversation["outputTokens"] == LLM_OUTPUT_TOKENS * 2
        assert conversation["totalCost"] == LLM_COST * 2
        assert conversation["projectId"] == self.project.id
        assert conversation["projects"] == [
            {"id": self.project.id, "name": self.project.name, "slug": self.project.slug}
        ]
        assert conversation["webUrl"].endswith(
            f"/organizations/{self.organization.slug}/explore/agents/conversations/"
            f"{conversation_id}/?project={self.project.id}"
        )
        assert conversation["timeSpan"] == 4000
        assert conversation["generationDuration"] > 0
        assert conversation["traceCount"] == 1
        assert conversation["startTimestamp"] > 0
        assert conversation["endTimestamp"] > 0
        assert conversation["endTimestamp"] >= conversation["startTimestamp"]
        assert set(conversation["flow"]) == {"Customer Support Agent", "Response Generator"}
        assert len(conversation["traceIds"]) == 1
        assert conversation["traceIds"][0] == trace_id
        # firstInput: first user message content from first ai_client span
        # lastOutput: gen_ai.response.text from last ai_client span
        assert conversation["firstInput"] == "Hello, I need help"
        assert conversation["lastOutput"] == last_response_text

    def _store_minimal_conversation(self, conversation_id: str, timestamp: datetime) -> None:
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=timestamp,
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            cost=LLM_COST,
            messages=[{"role": "user", "content": "Hello"}],
            response_text="Hi",
        )

    def test_direct_hit_header_set_for_single_id_lookup(self) -> None:
        """A conversation-ID search resolving to exactly one conversation sets the header."""
        now = before_now(days=15).replace(microsecond=0)
        conversation_id_1 = uuid4().hex
        conversation_id_2 = uuid4().hex
        self._store_minimal_conversation(conversation_id_1, now)
        self._store_minimal_conversation(conversation_id_2, now)

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "query": f"gen_ai.conversation.id:{conversation_id_1}",
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["conversationId"] == conversation_id_1
        assert response.has_header("X-Sentry-Direct-Hit")
        assert response["X-Sentry-Direct-Hit"] == "1"

    def test_direct_hit_header_not_set_for_negated_id_query(self) -> None:
        now = before_now(days=15).replace(microsecond=0)
        conversation_id_1 = uuid4().hex
        conversation_id_2 = uuid4().hex
        self._store_minimal_conversation(conversation_id_1, now)
        self._store_minimal_conversation(conversation_id_2, now)

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "query": f"gen_ai.conversation.id:!={conversation_id_1}",
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["conversationId"] == conversation_id_2
        assert not response.has_header("X-Sentry-Direct-Hit")

    def test_direct_hit_header_not_set_for_non_id_query(self) -> None:
        """A non-ID query resolving to a single conversation does not set the header."""
        now = before_now(days=16).replace(microsecond=0)
        self._store_minimal_conversation(uuid4().hex, now)

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1
        assert not response.has_header("X-Sentry-Direct-Hit")

    def test_direct_hit_header_not_set_when_id_lookup_matches_nothing(self) -> None:
        """A conversation-ID search that resolves to no conversation does not set the header."""
        now = before_now(days=17).replace(microsecond=0)
        self._store_minimal_conversation(uuid4().hex, now)

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "query": f"gen_ai.conversation.id:{uuid4().hex}",
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 0
        assert not response.has_header("X-Sentry-Direct-Hit")

    def test_conversation_spanning_multiple_traces(self) -> None:
        """Test a conversation with spans across multiple traces"""
        now = before_now(days=29).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id_1 = uuid4().hex
        trace_id_2 = uuid4().hex

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=3),
            op="gen_ai.invoke_agent",
            operation_type="agent",
            description="Research Agent",
            agent_name="Research Agent",
            trace_id=trace_id_1,
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=2),
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            cost=LLM_COST,
            trace_id=trace_id_1,
            messages=[{"role": "user", "content": "Research this topic"}],
            response_text="Here are the research results",
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.invoke_agent",
            operation_type="agent",
            description="Summarization Agent",
            agent_name="Summarization Agent",
            trace_id=trace_id_2,
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now,
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            cost=LLM_COST,
            trace_id=trace_id_2,
            messages=[{"role": "user", "content": "Summarize the results"}],
            response_text="Here is the summary",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["conversationId"] == conversation_id
        assert conversation["errors"] == 0
        assert conversation["llmCalls"] == 2
        assert conversation["toolCalls"] == 0
        assert conversation["totalTokens"] == LLM_TOKENS * 2
        assert conversation["totalCost"] == LLM_COST * 2
        assert conversation["traceCount"] == 2
        assert set(conversation["flow"]) == {"Research Agent", "Summarization Agent"}
        assert len(conversation["traceIds"]) == 2
        assert set(conversation["traceIds"]) == {trace_id_1, trace_id_2}

    def test_multiple_conversations(self) -> None:
        """Test multiple conversations are returned correctly"""
        now = before_now(days=24).replace(microsecond=0)
        conversation_id_1 = uuid4().hex
        conversation_id_2 = uuid4().hex

        self.store_ai_span(
            conversation_id=conversation_id_1,
            timestamp=now - timedelta(minutes=2),
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            cost=LLM_COST,
            messages=[{"role": "user", "content": "Hello"}],
            response_text="Hi there",
        )

        self.store_ai_span(
            conversation_id=conversation_id_2,
            timestamp=now - timedelta(minutes=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            cost=LLM_COST,
            messages=[{"role": "user", "content": "Help me"}],
            response_text="Sure thing",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 2

        assert response.data[0]["conversationId"] == conversation_id_2
        assert response.data[1]["conversationId"] == conversation_id_1

    def test_pagination(self) -> None:
        """Test pagination works correctly"""
        now = before_now(days=25).replace(microsecond=0)

        for i in range(3):
            conversation_id = uuid4().hex
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(minutes=i),
                op="gen_ai.chat",
                operation_type="ai_client",
                messages=[{"role": "user", "content": "test"}],
                response_text="test response",
            )

        query = {
            "project": [self.project.id],
            "per_page": "2",
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 2

        links = parse_link_header(response.headers["Link"])
        next_link = next(link for link in links.values() if link["rel"] == "next")
        assert next_link["results"] == "true"
        assert next_link["cursor"]

        query["cursor"] = next_link["cursor"]
        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

    def test_zero_values(self) -> None:
        """Test conversations with zero values for token metrics but with input/output"""
        now = before_now(days=26).replace(microsecond=0)
        conversation_id = uuid4().hex

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now,
            op="gen_ai.chat",
            operation_type="ai_client",
            messages=[{"role": "user", "content": "test"}],
            response_text="test response",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200, response.data
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["conversationId"] == conversation_id
        assert conversation["errors"] == 0
        assert conversation["llmCalls"] == 1
        assert conversation["toolCalls"] == 0
        assert conversation["totalTokens"] == 0
        assert conversation["inputTokens"] == 0
        assert conversation["outputTokens"] == 0
        assert conversation["totalCost"] == 0.0
        assert conversation["flow"] == []
        assert len(conversation["traceIds"]) == 1
        assert conversation["firstInput"] == "test"
        assert conversation["lastOutput"] == "test response"
        assert conversation["user"] is None

    def test_mixed_error_statuses(self) -> None:
        """Test that various error statuses are counted correctly"""
        now = before_now(days=27).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        statuses = [
            "ok",
            "cancelled",
            "unknown",
            "internal_error",
            "resource_exhausted",
            "invalid_argument",
        ]

        for i, span_status in enumerate(statuses):
            extra_kwargs: dict[str, Any] = {}
            if i == 0:
                extra_kwargs["messages"] = [{"role": "user", "content": "test"}]
                extra_kwargs["response_text"] = "test response"
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=i),
                op="gen_ai.chat",
                operation_type="ai_client",
                status=span_status,
                trace_id=trace_id,
                **extra_kwargs,
            )
        # A failed span without an AI operation is not a conversation error.
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now,
            op="http.client",
            status="internal_error",
            trace_id=trace_id,
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["errors"] == 3

    def test_complete_conversation_data_across_time_range(self) -> None:
        """Test that conversations show complete data even when spans are outside time range"""
        now = before_now(days=15).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        old_span_time = now - timedelta(days=7)
        recent_span_time = now - timedelta(minutes=10)

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=old_span_time,
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=100,
            cost=0.01,
            trace_id=trace_id,
            messages=[{"role": "user", "content": "old request"}],
            response_text="old response",
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=recent_span_time,
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=50,
            input_tokens=35,
            output_tokens=15,
            cost=0.005,
            trace_id=trace_id,
            messages=[{"role": "user", "content": "recent request"}],
            response_text="recent response",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=2)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["conversationId"] == conversation_id
        assert conversation["llmCalls"] == 1
        assert conversation["totalTokens"] == 50
        assert conversation["inputTokens"] == 35
        assert conversation["outputTokens"] == 15
        assert conversation["totalCost"] == 0.005

    def test_conversation_without_ai_client_spans_included(self) -> None:
        """Conversations are surfaced based on gen_ai.operation.type, even without LLM I/O"""
        now = before_now(days=12).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        # Only agent and tool spans, no ai_client spans with input/output
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=2),
            op="gen_ai.invoke_agent",
            operation_type="agent",
            agent_name="Test Agent",
            trace_id=trace_id,
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.execute_tool",
            operation_type="tool",
            tool_name="weather",
            trace_id=trace_id,
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1
        conversation = response.data[0]
        assert conversation["conversationId"] == conversation_id
        assert conversation["toolNames"] == ["weather"]
        assert conversation["firstInput"] is None
        assert conversation["lastOutput"] is None

    def test_query_filter_by_tool_name(self) -> None:
        """Test that a tool-name query filters conversations by the tools they used"""
        now = before_now(days=24).replace(microsecond=0)
        conversation_with_tool = uuid4().hex
        conversation_without_tool = uuid4().hex

        # Conversation that uses the weather tool
        self.store_ai_span(
            conversation_id=conversation_with_tool,
            timestamp=now - timedelta(seconds=3),
            op="gen_ai.chat",
            operation_type="ai_client",
            messages=[{"role": "user", "content": "What is the weather?"}],
            response_text="Let me check",
        )
        self.store_ai_span(
            conversation_id=conversation_with_tool,
            timestamp=now - timedelta(seconds=2),
            op="gen_ai.execute_tool",
            operation_type="tool",
            tool_name="weather",
        )

        # Conversation that does not use the weather tool
        self.store_ai_span(
            conversation_id=conversation_without_tool,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            messages=[{"role": "user", "content": "Tell me a joke"}],
            response_text="Here is one",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "query": "gen_ai.tool.name:weather",
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1
        assert response.data[0]["conversationId"] == conversation_with_tool

    def _store_tree_conversation(
        self,
        conversation_id: str,
        tree: str | None,
        timestamp: datetime,
        project: Project | None = None,
        cost: float = LLM_COST,
    ) -> None:
        """An agent span that carries the tree, and an LLM call that doesn't."""
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=timestamp,
            op="gen_ai.invoke_agent",
            operation_type="agent",
            agent_name="agent",
            conversation_tree=tree,
            project=project,
        )
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=timestamp + timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            tokens=LLM_TOKENS,
            cost=cost,
            project=project,
        )

    def _tree_query(self, now: datetime, query: str) -> dict[str, Any]:
        return {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "query": query,
        }

    def test_conversation_tree_lookup(self) -> None:
        now = before_now(days=3).replace(microsecond=0)
        root, child, grandchild, other = (uuid4().hex for _ in range(4))
        self._store_tree_conversation(root, root, now)
        self._store_tree_conversation(child, f"{root}~{child}", now + timedelta(seconds=10))
        self._store_tree_conversation(
            grandchild, f"{root}~{child}~{grandchild}", now + timedelta(seconds=20)
        )
        # Shares the root's ID as a prefix, but isn't in its tree.
        self._store_tree_conversation(other, f"{root}x~{other}", now + timedelta(seconds=30))

        response = self.do_request(
            {
                **self._tree_query(now, f'gen_ai.conversation.tree:"{root}~*"'),
                "sort": "conversation.conversationId",
            }
        )
        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == sorted([grandchild, child])
        assert {row["conversationId"]: row["conversationTree"] for row in response.data} == {
            grandchild: f"{root}~{child}~{grandchild}",
            child: f"{root}~{child}",
        }
        # Totals still cover the conversation's spans that don't set the tree.
        child_row = next(row for row in response.data if row["conversationId"] == child)
        assert child_row["llmCalls"] == 1
        assert child_row["totalTokens"] == LLM_TOKENS

        response = self.do_request(
            self._tree_query(
                now,
                f'gen_ai.conversation.tree:"{root}~*" !gen_ai.conversation.tree:"{root}~*~*"',
            )
        )
        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [child]

    def test_conversation_tree_lookup_sorts_by_latest_span_of_every_span(self) -> None:
        now = before_now(days=3).replace(microsecond=0)
        root, quiet, active = (uuid4().hex for _ in range(3))
        # `active` started first but has the latest span, which doesn't carry the tree.
        for conversation_id, tree_at, latest_at in ((active, 0, 60), (quiet, 30, 31)):
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now + timedelta(seconds=tree_at),
                op="gen_ai.invoke_agent",
                operation_type="agent",
                conversation_tree=f"{root}~{conversation_id}",
            )
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now + timedelta(seconds=latest_at),
                op="gen_ai.chat",
                operation_type="ai_client",
            )

        response = self.do_request(
            {
                **self._tree_query(now, f'gen_ai.conversation.tree:"{root}~*"'),
                "sort": "-conversation.age",
            }
        )
        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [active, quiet]

    def test_conversation_tree_lookup_sorts_by_totals_over_every_span(self) -> None:
        now = before_now(days=3).replace(microsecond=0)
        root = uuid4().hex
        # Ties on the sort fall back to the conversation ID, so a sort that only counted
        # the agent spans, which carry no cost, would put `cheap` first.
        cheap, expensive = f"a-{uuid4().hex}", f"b-{uuid4().hex}"
        self._store_tree_conversation(cheap, f"{root}~{cheap}", now, cost=0.001)
        self._store_tree_conversation(expensive, f"{root}~{expensive}", now, cost=0.5)

        response = self.do_request(
            {
                **self._tree_query(now, f'gen_ai.conversation.tree:"{root}~*"'),
                "sort": "-conversation.totalCost",
            }
        )
        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [expensive, cheap]

    def test_conversation_tree_lookup_matches_special_characters_literally(self) -> None:
        now = before_now(days=3).replace(microsecond=0)
        # `%7E` is an encoded `~`; `%`, `_`, `*`, `"`, and `\` are search or LIKE syntax.
        root = 'r%7E_*"\\'
        child, lookalike = uuid4().hex, uuid4().hex
        self._store_tree_conversation(child, f"{root}~{child}", now)
        self._store_tree_conversation(lookalike, f'rx%7EX_*"\\~{lookalike}', now)

        escaped_root = root.replace("\\", "\\\\").replace("*", "\\*").replace('"', '\\"')
        response = self.do_request(
            self._tree_query(now, f'gen_ai.conversation.tree:"{escaped_root}~*"')
        )
        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [child]

    def test_conversation_tree_lookup_ignores_spans_without_operation_type(self) -> None:
        now = before_now(days=3).replace(microsecond=0)
        root, child = uuid4().hex, uuid4().hex
        self.store_ai_span(
            conversation_id=child,
            timestamp=now,
            op="function",
            conversation_tree=f"{root}~{child}",
        )
        self._store_tree_conversation(child, None, now)

        response = self.do_request(self._tree_query(now, f'gen_ai.conversation.tree:"{root}~*"'))
        assert response.status_code == 200, response.data
        assert response.data == []

    def test_conversation_tree_lookup_stays_in_requested_projects(self) -> None:
        now = before_now(days=3).replace(microsecond=0)
        other_project = self.create_project(organization=self.organization)
        root, child, other_child = (uuid4().hex for _ in range(3))
        self._store_tree_conversation(child, f"{root}~{child}", now)
        self._store_tree_conversation(
            other_child, f"{root}~{other_child}", now, project=other_project
        )

        response = self.do_request(self._tree_query(now, f'gen_ai.conversation.tree:"{root}~*"'))
        assert response.status_code == 200, response.data
        assert [row["conversationId"] for row in response.data] == [child]

    @patch(
        "sentry.ai_monitoring.endpoints.organization_ai_conversations.Spans.run_table_query",
        return_value={"data": []},
    )
    def test_tree_lookup_uses_tree_referrer(self, run_table_query: MagicMock) -> None:
        tree_query = 'gen_ai.conversation.tree:"root~*"'
        response = self.do_request(
            {
                "project": [self.project.id],
                "query": tree_query,
                "sort": "conversation.conversationId",
            }
        )
        assert response.status_code == 200, response.data
        assert run_table_query.call_args.kwargs["referrer"] == "api.ai-conversations.tree"

        for query in (
            {"query": "gen_ai.tool.name:a"},
            {"query": tree_query},
            {"query": tree_query, "sort": "-conversation.totalCost"},
        ):
            response = self.do_request({"project": [self.project.id], **query})
            assert response.status_code == 200, response.data
            assert run_table_query.call_args.kwargs["referrer"] == "api.ai-conversations"

    def test_conversation_tree_is_null_without_tree(self) -> None:
        now = before_now(days=3).replace(microsecond=0)
        conversation_id = uuid4().hex
        self._store_tree_conversation(conversation_id, None, now)

        response = self.do_request(self._tree_query(now, ""))
        assert response.status_code == 200, response.data
        assert response.data[0]["conversationTree"] is None

    @patch("sentry.analytics.record")
    def test_records_returned_conversation_trees(self, record: MagicMock) -> None:
        now = before_now(days=3).replace(microsecond=0)
        root, child, untracked = (uuid4().hex for _ in range(3))
        self._store_tree_conversation(root, root, now)
        self._store_tree_conversation(child, f"{root}~{child}", now)
        self._store_tree_conversation(untracked, None, now)

        response = self.do_request(self._tree_query(now, ""))
        assert response.status_code == 200, response.data
        assert_last_analytics_event(
            record,
            AIConversationTreeReturnedEvent(
                organization_id=self.organization.id,
                user_id=self.user.id,
                endpoint="list",
                conversation_count=2,
                project_ids=[self.project.id],
                tree_lookup=False,
            ),
        )

        response = self.do_request(
            {
                **self._tree_query(now, f'gen_ai.conversation.tree:"{root}~*"'),
                "sort": "conversation.conversationId",
            }
        )
        assert response.status_code == 200, response.data
        assert_last_analytics_event(
            record,
            AIConversationTreeReturnedEvent(
                organization_id=self.organization.id,
                user_id=self.user.id,
                endpoint="list",
                conversation_count=1,
                project_ids=[self.project.id],
                tree_lookup=True,
            ),
        )

    @patch("sentry.analytics.record")
    def test_does_not_record_conversations_without_trees(self, record: MagicMock) -> None:
        now = before_now(days=3).replace(microsecond=0)
        self._store_tree_conversation(uuid4().hex, None, now)

        response = self.do_request(self._tree_query(now, ""))
        assert response.status_code == 200, response.data
        assert_not_analytics_event(record, AIConversationTreeReturnedEvent)

    def test_conversation_with_user_data(self) -> None:
        """Test that user data is extracted from spans and returned in the response"""
        now = before_now(days=13).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        # First span with user data (earliest timestamp)
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=3),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            user_id="user-123",
            user_email="test@example.com",
            user_username="testuser",
            user_ip="192.168.1.1",
            messages=[{"role": "user", "content": "Hello"}],
            response_text="Hi there",
        )

        # Second span with different user data (should not override first)
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=2),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            user_id="user-456",
            user_email="other@example.com",
            messages=[{"role": "user", "content": "Thanks"}],
            response_text="You're welcome",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        # User should be from the first span (earliest timestamp)
        assert conversation["user"] is not None
        assert conversation["user"]["id"] == "user-123"
        assert conversation["user"]["email"] == "test@example.com"
        assert conversation["user"]["username"] == "testuser"
        assert conversation["user"]["ip_address"] == "192.168.1.1"

    def test_conversation_with_partial_user_data(self) -> None:
        """Test that user is returned even with partial user data"""
        now = before_now(days=14).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        # Span with only email
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            user_email="partial@example.com",
            messages=[{"role": "user", "content": "Hello"}],
            response_text="Hi there",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["user"] is not None
        assert conversation["user"]["id"] is None
        assert conversation["user"]["email"] == "partial@example.com"
        assert conversation["user"]["username"] is None
        assert conversation["user"]["ip_address"] is None

    def test_new_format_input_output_messages(self) -> None:
        """Test that new format gen_ai.input.messages and gen_ai.output.messages are parsed correctly"""
        now = before_now(days=16).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        first_user_content = "What is the weather today?"
        last_response_text = "It's sunny and warm!"

        # New format with parts array
        input_messages = [
            {
                "role": "user",
                "parts": [{"type": "text", "content": first_user_content}],
            }
        ]
        output_messages = [
            {
                "role": "assistant",
                "parts": [{"type": "text", "content": last_response_text}],
            }
        ]

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            input_messages=input_messages,
            output_messages=output_messages,
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["firstInput"] == first_user_content
        assert conversation["lastOutput"] == last_response_text

    def test_new_format_with_multiple_text_parts(self) -> None:
        """Test that multiple text parts are concatenated correctly"""
        now = before_now(days=17).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        # New format with multiple text parts
        input_messages = [
            {
                "role": "user",
                "parts": [
                    {"type": "text", "content": "First part."},
                    {"type": "text", "content": "Second part."},
                ],
            }
        ]
        output_messages = [
            {
                "role": "assistant",
                "parts": [
                    {"type": "text", "content": "Response part one."},
                    {"type": "text", "content": "Response part two."},
                ],
            }
        ]

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            input_messages=input_messages,
            output_messages=output_messages,
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        # Multiple text parts should be concatenated with newline
        assert conversation["firstInput"] == "First part.\nSecond part."
        assert conversation["lastOutput"] == "Response part one.\nResponse part two."

    def test_new_format_priority_over_old_format(self) -> None:
        """Test that new format attributes take priority over old format when both exist"""
        now = before_now(days=18).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        old_user_content = "Old format user message"
        old_response_text = "Old format response"
        new_user_content = "New format user message"
        new_response_text = "New format response"

        # Old format
        old_messages = [{"role": "user", "content": old_user_content}]

        # New format with parts array
        input_messages = [
            {
                "role": "user",
                "parts": [{"type": "text", "content": new_user_content}],
            }
        ]
        output_messages = [
            {
                "role": "assistant",
                "parts": [{"type": "text", "content": new_response_text}],
            }
        ]

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            messages=old_messages,  # Old format
            response_text=old_response_text,  # Old format
            input_messages=input_messages,  # New format (should take priority)
            output_messages=output_messages,  # New format (should take priority)
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        # New format should take priority
        assert conversation["firstInput"] == new_user_content
        assert conversation["lastOutput"] == new_response_text

    def test_structured_user_part_populates_first_input(self) -> None:
        now = before_now(days=19).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        input_messages = [
            {
                "role": "user",
                "parts": [
                    {
                        "type": "object",
                        "data": {"question": "Weather in Paris?"},
                    }
                ],
            }
        ]

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            input_messages=input_messages,
            output_messages=[{"role": "assistant", "content": "It's rainy"}],
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert response.data[0]["firstInput"] == (
            '{"type": "object", "data": {"question": "Weather in Paris?"}}'
        )

    def _store_agent_turn(
        self,
        conversation_id: str,
        timestamp: Any,
        generation_output: list[dict[str, Any]] | None = None,
    ) -> None:
        trace_id = uuid4().hex
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=timestamp,
            op="gen_ai.invoke_agent",
            operation_type="agent",
            trace_id=trace_id,
            input_messages=[
                {"role": "user", "parts": [{"type": "text", "content": "Weather in Vienna?"}]}
            ],
            output_messages=[
                {
                    "role": "assistant",
                    "parts": [
                        {"type": "text", "content": "I'll look it up."},
                        {"type": "tool_call", "id": "tc1", "name": "web_fetch"},
                    ],
                },
                {"role": "tool", "parts": [{"type": "tool_call_response", "id": "tc1"}]},
                {"role": "assistant", "parts": [{"type": "text", "content": "Sunny, 20°C"}]},
            ],
        )
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=timestamp + timedelta(milliseconds=100),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            output_messages=generation_output,
        )

    def _request_conversation(self, now: Any) -> dict[str, Any]:
        response = self.do_request(
            {
                "project": [self.project.id],
                "start": (now - timedelta(hours=1)).isoformat(),
                "end": (now + timedelta(hours=1)).isoformat(),
            }
        )
        assert response.status_code == 200
        assert len(response.data) == 1
        return response.data[0]

    def test_agent_messages_populate_input_and_output(self) -> None:
        now = before_now(days=20).replace(microsecond=0)
        self._store_agent_turn(uuid4().hex, now - timedelta(seconds=1))

        conversation = self._request_conversation(now)
        assert conversation["firstInput"] == "Weather in Vienna?"
        # Only the turn's final assistant step, not every step joined together.
        assert conversation["lastOutput"] == "Sunny, 20°C"

    def test_generation_messages_take_priority_over_agent(self) -> None:
        now = before_now(days=20).replace(microsecond=0)
        self._store_agent_turn(
            uuid4().hex,
            now - timedelta(seconds=1),
            generation_output=[{"role": "assistant", "content": "From the generation"}],
        )

        conversation = self._request_conversation(now)
        assert conversation["lastOutput"] == "From the generation"
        # The generation has no input of its own, so input still falls back.
        assert conversation["firstInput"] == "Weather in Vienna?"

    def test_tool_names_populated(self) -> None:
        """Test that toolNames is populated with distinct tool names from tool spans"""
        now = before_now(days=21).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        spans = [
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=5),
                op="gen_ai.chat",
                operation_type="ai_client",
                trace_id=trace_id,
                messages=[{"role": "user", "content": "Use tools to help me"}],
                response_text="I'll use some tools",
                store=False,
            ),
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=4),
                op="gen_ai.execute_tool",
                operation_type="tool",
                trace_id=trace_id,
                tool_name="weather_api",
                store=False,
            ),
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=3),
                op="gen_ai.execute_tool",
                operation_type="tool",
                trace_id=trace_id,
                tool_name="calculator",
                store=False,
            ),
            # Duplicate tool call should not create duplicate entry
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=2),
                op="gen_ai.execute_tool",
                operation_type="tool",
                trace_id=trace_id,
                tool_name="weather_api",
                store=False,
            ),
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=1),
                op="gen_ai.execute_tool",
                operation_type="tool",
                trace_id=trace_id,
                tool_name="search",
                store=False,
            ),
        ]
        self.store_spans(spans)

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        # toolNames should be sorted and distinct
        assert conversation["toolNames"] == ["calculator", "search", "weather_api"]
        assert conversation["toolCalls"] == 4
        assert conversation["toolErrors"] == 0

    def test_tool_errors_counted(self) -> None:
        """Test that toolErrors counts only failed tool spans"""
        now = before_now(days=29).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        spans = [
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=5),
                op="gen_ai.chat",
                operation_type="ai_client",
                trace_id=trace_id,
                messages=[{"role": "user", "content": "Run some tools"}],
                response_text="Running tools",
                store=False,
            ),
            # Successful tool call
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=4),
                op="gen_ai.execute_tool",
                operation_type="tool",
                status="ok",
                trace_id=trace_id,
                tool_name="weather_api",
                store=False,
            ),
            # Failed tool call
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=3),
                op="gen_ai.execute_tool",
                operation_type="tool",
                status="internal_error",
                trace_id=trace_id,
                tool_name="database_query",
                store=False,
            ),
            # Another failed tool call
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=2),
                op="gen_ai.execute_tool",
                operation_type="tool",
                status="resource_exhausted",
                trace_id=trace_id,
                tool_name="external_api",
                store=False,
            ),
            # Successful tool call
            self.store_ai_span(
                conversation_id=conversation_id,
                timestamp=now - timedelta(seconds=1),
                op="gen_ai.execute_tool",
                operation_type="tool",
                status="ok",
                trace_id=trace_id,
                tool_name="calculator",
                store=False,
            ),
        ]
        self.store_spans(spans)

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["toolCalls"] == 4
        assert conversation["toolErrors"] == 2
        assert set(conversation["toolNames"]) == {
            "weather_api",
            "database_query",
            "external_api",
            "calculator",
        }

    def test_empty_tool_names_when_no_tool_calls(self) -> None:
        """Test that toolNames is empty when there are no tool calls"""
        now = before_now(days=23).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        # Only LLM calls, no tool calls
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=2),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            messages=[{"role": "user", "content": "Hello"}],
            response_text="Hi there",
        )

        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.invoke_agent",
            operation_type="agent",
            agent_name="Test Agent",
            trace_id=trace_id,
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        assert conversation["toolNames"] == []
        assert conversation["toolCalls"] == 0
        assert conversation["toolErrors"] == 0

    def test_tokens_only_counted_from_ai_client_spans(self) -> None:
        """Test that tokens and costs are only counted from ai_client spans, not agent spans.

        This prevents double counting when both agent spans and their
        child ai_client spans have token/cost data.
        """
        now = before_now(days=24).replace(microsecond=0)
        conversation_id = uuid4().hex
        trace_id = uuid4().hex

        # Agent span with tokens/cost (should NOT be counted)
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=2),
            op="gen_ai.invoke_agent",
            operation_type="agent",
            description="Test Agent",
            agent_name="Test Agent",
            trace_id=trace_id,
            tokens=500,
            input_tokens=350,
            output_tokens=150,
            cost=0.05,
        )

        # ai_client span with tokens/cost (should be counted)
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=now - timedelta(seconds=1),
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=trace_id,
            tokens=100,
            input_tokens=70,
            output_tokens=30,
            cost=0.01,
            messages=[{"role": "user", "content": "test"}],
            response_text="test response",
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200
        assert len(response.data) == 1

        conversation = response.data[0]
        # Tokens and cost should only come from ai_client span (100, 0.01)
        # NOT the sum of both spans (600, 0.06) which would be double counting
        assert conversation["totalTokens"] == 100
        assert conversation["inputTokens"] == 70
        assert conversation["outputTokens"] == 30
        assert conversation["totalCost"] == 0.01
        # Verify counts are correct
        assert conversation["llmCalls"] == 1
        assert conversation["flow"] == ["Test Agent"]

    def _store_conversation_span(
        self, conversation_id: str, timestamp: datetime, project: Project | None = None
    ) -> None:
        """Store one minimal ai_client span so a conversation shows up in the list."""
        self.store_ai_span(
            conversation_id=conversation_id,
            timestamp=timestamp,
            op="gen_ai.chat",
            operation_type="ai_client",
            trace_id=uuid4().hex,
            messages=[{"role": "user", "content": "hello"}],
            response_text="hi",
            project=project,
        )

    def test_title_from_metadata(self) -> None:
        """A stored title for this project is returned on the conversation."""
        now = before_now(days=25).replace(microsecond=0)
        conversation_id = uuid4().hex

        self._store_conversation_span(conversation_id, now)
        self.create_ai_conversation_metadata(
            project=self.project,
            conversation_id=conversation_id,
            title="Refund a duplicate charge",
            title_source_timestamp=now,
        )

        query = {
            "project": [self.project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200, response.data
        assert len(response.data) == 1
        assert response.data[0]["title"] == "Refund a duplicate charge"

    def test_title_not_taken_from_unrelated_project(self) -> None:
        """A same-named conversation in another project must not supply the title."""
        now = before_now(days=25).replace(microsecond=0)
        conversation_id = uuid4().hex
        other_project = self.create_project(organization=self.organization)

        self._store_conversation_span(conversation_id, now)
        self.create_ai_conversation_metadata(
            project=other_project,
            conversation_id=conversation_id,
            title="Someone else's conversation",
            title_source_timestamp=now,
        )

        query = {
            "project": [self.project.id, other_project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200, response.data
        assert len(response.data) == 1
        assert response.data[0]["title"] is None

    def test_title_earliest_source_timestamp_wins_across_projects(self) -> None:
        """Across projects, earliest title_source_timestamp wins (not lowest project id)."""
        now = before_now(days=25).replace(microsecond=0)
        conversation_id = uuid4().hex
        lower_project = self.create_project(organization=self.organization)
        higher_project = self.create_project(organization=self.organization)
        assert lower_project.id < higher_project.id

        self._store_conversation_span(
            conversation_id, now - timedelta(seconds=2), project=lower_project
        )
        self._store_conversation_span(
            conversation_id, now - timedelta(seconds=1), project=higher_project
        )

        self.create_ai_conversation_metadata(
            project=lower_project,
            conversation_id=conversation_id,
            title="Later titled project",
            title_source_timestamp=now - timedelta(seconds=1),
        )
        self.create_ai_conversation_metadata(
            project=higher_project,
            conversation_id=conversation_id,
            title="Earlier titled project",
            title_source_timestamp=now - timedelta(seconds=2),
        )

        query = {
            "project": [lower_project.id, higher_project.id],
            "start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
        }

        response = self.do_request(query)
        assert response.status_code == 200, response.data
        assert len(response.data) == 1
        assert response.data[0]["title"] == "Earlier titled project"
        assert response.data[0]["projects"] == [
            {"id": lower_project.id, "name": lower_project.name, "slug": lower_project.slug}
        ]
        assert response.data[0]["webUrl"].endswith(
            f"/{conversation_id}/?project={lower_project.id}"
        )

    def test_returns_classifiers(self) -> None:
        now = before_now(hours=1).replace(microsecond=0)
        refused = self.create_telemetry_classifier(name="Refused", result_attribute="refused")
        self.create_telemetry_classifier(result_attribute="without_result")
        for conversation_id in ("classified", "unclassified"):
            self.store_ai_span(conversation_id, now, operation_type="ai_client")
        for minutes, attributes in [
            (0, {"sentry.enrichment.refused": 0.1}),
            (1, {"sentry.enrichment.refused": 0.9}),
            (2, {"sentry.enrichment.deleted_classifier": 0.1}),
        ]:
            result = self.create_enrichment_attributes(
                attributes,
                timestamp=now + timedelta(minutes=minutes),
                conversation_id="classified",
            )
            self.store_eap_items([result])
        params = {"project": [self.project.id], "sort": "conversation.conversationId"}

        with self.feature("organizations:classifiers-ui"):
            response = self.do_request(params)

        assert response.status_code == 200, response.data
        assert [row["classifiers"] for row in response.data] == [
            [
                {
                    "classifierId": str(refused.id),
                    "name": "Refused",
                    "resultAttribute": "refused",
                    "outputType": "binary",
                    "label": "true",
                }
            ],
            [],
        ]
        assert "classifiers" not in self.do_request(params).data[0]

    def test_classifier_filters(self) -> None:
        now = before_now(hours=1).replace(microsecond=0)
        self.create_telemetry_classifier(result_attribute="refused")
        for conversation_id, probability in [("yes", 0.9), ("no", 0.1)]:
            span = self.store_ai_span(conversation_id, now, operation_type="ai_client")
            # Each classifier writes its own item.
            for attribute, value in [("refused", probability), ("other", 0.9)]:
                result = self.create_enrichment_attributes(
                    {f"sentry.enrichment.{attribute}": value},
                    timestamp=now,
                    trace_id=span["trace_id"],
                )
                self.store_eap_items([result])

        for query, expected in [
            ("sentry.enrichment.refused:true", ["yes"]),
            ("!sentry.enrichment.refused:true", ["no"]),
            ("gen_ai.operation.type:ai_client AND sentry.enrichment.refused:false", ["no"]),
            ("sentry.enrichment.unknown:true", None),
            ("sentry.enrichment.refused:>0.5", None),
            ("sentry.enrichment.refused:true OR gen_ai.tool.name:search", None),
            (
                "(sentry.enrichment.refused:true OR sentry.enrichment.refused:false) "
                "and (gen_ai.operation.type:ai_client)",
                ["no", "yes"],
            ),
            (
                "gen_ai.tool.name:search sentry.enrichment.refused:true "
                "OR sentry.enrichment.refused:false",
                None,
            ),
            ("sentry.enrichment.refused:true conversation.llmCalls:>0", ["yes"]),
            (
                "(gen_ai.tool.name:x OR gen_ai.operation.type:ai_client) "
                "and (sentry.enrichment.refused:true)",
                ["yes"],
            ),
        ]:
            params = {"project": [self.project.id], "query": query}
            with self.feature("organizations:classifiers-ui"):
                response = self.do_request(params)
            assert response.status_code == (400 if expected is None else 200), query
            if expected is not None:
                assert [row["conversationId"] for row in response.data] == expected, query

        # Without the feature, it's a regular span attribute that no span has.
        response = self.do_request({**params, "query": "sentry.enrichment.refused:true"})
        assert response.status_code == 200, response.data
        assert response.data == []
