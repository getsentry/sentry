from typing import Any
from unittest import TestCase, mock

import pytest
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeAggregation,
    AttributeKey,
    AttributeValue,
    ExtrapolationMode,
    Function,
    IntArray,
    StrArray,
)
from sentry_protos.snuba.v1.trace_item_filter_pb2 import (
    AndFilter,
    AnyAttributeFilter,
    ComparisonFilter,
    NotFilter,
    OrFilter,
    TraceItemFilter,
)

from sentry import features
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.search.eap.columns import ColumnDefinitions
from sentry.search.eap.ourlogs.definitions import OURLOG_DEFINITIONS
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.spans.definitions import SPAN_DEFINITIONS
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.ourlogs import OurLogs
from sentry.testutils.helpers.features import with_feature
from sentry.users.services.user import RpcUser


class OurLogsRunTableQueryTest(TestCase):
    def test_no_selected_columns_raises_before_rpc(self) -> None:
        """An empty column list should be rejected the same way sentry.snuba.errors
        rejects it, before ever reaching the RPC (which would otherwise return a
        generic 500)."""
        with pytest.raises(InvalidSearchQuery, match="No columns selected"):
            OurLogs.run_table_query(
                params=SnubaParams(),
                query_string="",
                selected_columns=[],
                orderby=None,
                offset=0,
                limit=10,
                referrer="test",
                config=SearchResolverConfig(),
            )


class SearchResolverQueryTest(TestCase):
    def setUp(self) -> None:
        self.resolver = SearchResolver(
            params=SnubaParams(), config=SearchResolverConfig(), definitions=OURLOG_DEFINITIONS
        )
        self.organization = Organization(id=1, slug="org-slug")
        self.regex_resolver = SearchResolver(
            params=SnubaParams(organization=self.organization),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )

    def test_freetext_search_query(self) -> None:
        where, having, _ = self.resolver.resolve_query("foo")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_LIKE,
                value=AttributeValue(val_str="%foo%"),
            )
        )
        assert having is None

    def test_simple_query(self) -> None:
        where, having, _ = self.resolver.resolve_query("message:foo")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="foo"),
            )
        )
        assert having is None

    def test_negation(self) -> None:
        where, having, _ = self.resolver.resolve_query("!message:foo")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_NOT_EQUALS,
                value=AttributeValue(val_str="foo"),
            )
        )
        assert having is None

    def test_in_filter(self) -> None:
        where, having, _ = self.resolver.resolve_query("message:[foo,bar,baz]")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_IN,
                value=AttributeValue(val_str_array=StrArray(values=["foo", "bar", "baz"])),
            )
        )
        assert having is None

    def test_not_in_filter(self) -> None:
        where, having, _ = self.resolver.resolve_query("!message:[foo,bar,baz]")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_NOT_IN,
                value=AttributeValue(val_str_array=StrArray(values=["foo", "bar", "baz"])),
            )
        )
        assert having is None

    def test_in_numeric_filter(self) -> None:
        where, having, _ = self.resolver.resolve_query("severity_number:[123,456,789]")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.severity_number", type=AttributeKey.Type.TYPE_INT),
                op=ComparisonFilter.OP_IN,
                value=AttributeValue(val_int_array=IntArray(values=[123, 456, 789])),
            )
        )
        assert having is None

    def test_greater_than_numeric_filter(self) -> None:
        where, having, _ = self.resolver.resolve_query("severity_number:>123")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.severity_number", type=AttributeKey.Type.TYPE_INT),
                op=ComparisonFilter.OP_GREATER_THAN,
                value=AttributeValue(val_int=123),
            )
        )
        assert having is None

    def test_query_with_and(self) -> None:
        where, having, _ = self.resolver.resolve_query("message:foo severity_text:bar")
        assert where == TraceItemFilter(
            and_filter=AndFilter(
                filters=[
                    TraceItemFilter(
                        comparison_filter=ComparisonFilter(
                            key=AttributeKey(
                                name="sentry.body", type=AttributeKey.Type.TYPE_STRING
                            ),
                            op=ComparisonFilter.OP_EQUALS,
                            value=AttributeValue(val_str="foo"),
                        )
                    ),
                    TraceItemFilter(
                        comparison_filter=ComparisonFilter(
                            key=AttributeKey(
                                name="sentry.severity_text", type=AttributeKey.Type.TYPE_STRING
                            ),
                            op=ComparisonFilter.OP_EQUALS,
                            value=AttributeValue(val_str="bar"),
                        )
                    ),
                ]
            )
        )
        assert having is None

    def test_query_with_or(self) -> None:
        where, having, _ = self.resolver.resolve_query("message:foo or severity_text:bar")
        assert where == TraceItemFilter(
            or_filter=OrFilter(
                filters=[
                    TraceItemFilter(
                        comparison_filter=ComparisonFilter(
                            key=AttributeKey(
                                name="sentry.body", type=AttributeKey.Type.TYPE_STRING
                            ),
                            op=ComparisonFilter.OP_EQUALS,
                            value=AttributeValue(val_str="foo"),
                        )
                    ),
                    TraceItemFilter(
                        comparison_filter=ComparisonFilter(
                            key=AttributeKey(
                                name="sentry.severity_text", type=AttributeKey.Type.TYPE_STRING
                            ),
                            op=ComparisonFilter.OP_EQUALS,
                            value=AttributeValue(val_str="bar"),
                        )
                    ),
                ]
            )
        )
        assert having is None

    def test_query_with_or_and_brackets(self) -> None:
        where, having, _ = self.resolver.resolve_query(
            "(message:123 and severity_text:345) or (message:foo and severity:bar)"
        )
        assert where == TraceItemFilter(
            or_filter=OrFilter(
                filters=[
                    TraceItemFilter(
                        and_filter=AndFilter(
                            filters=[
                                TraceItemFilter(
                                    comparison_filter=ComparisonFilter(
                                        key=AttributeKey(
                                            name="sentry.body", type=AttributeKey.Type.TYPE_STRING
                                        ),
                                        op=ComparisonFilter.OP_EQUALS,
                                        value=AttributeValue(val_str="123"),
                                    )
                                ),
                                TraceItemFilter(
                                    comparison_filter=ComparisonFilter(
                                        key=AttributeKey(
                                            name="sentry.severity_text",
                                            type=AttributeKey.Type.TYPE_STRING,
                                        ),
                                        op=ComparisonFilter.OP_EQUALS,
                                        value=AttributeValue(val_str="345"),
                                    )
                                ),
                            ]
                        )
                    ),
                    TraceItemFilter(
                        and_filter=AndFilter(
                            filters=[
                                TraceItemFilter(
                                    comparison_filter=ComparisonFilter(
                                        key=AttributeKey(
                                            name="sentry.body", type=AttributeKey.Type.TYPE_STRING
                                        ),
                                        op=ComparisonFilter.OP_EQUALS,
                                        value=AttributeValue(val_str="foo"),
                                    )
                                ),
                                TraceItemFilter(
                                    comparison_filter=ComparisonFilter(
                                        key=AttributeKey(
                                            name="sentry.severity_text",
                                            type=AttributeKey.Type.TYPE_STRING,
                                        ),
                                        op=ComparisonFilter.OP_EQUALS,
                                        value=AttributeValue(val_str="bar"),
                                    )
                                ),
                            ]
                        )
                    ),
                ]
            )
        )

    def test_empty_query(self) -> None:
        where, having, _ = self.resolver.resolve_query("")
        assert where is None
        assert having is None

    def test_none_query(self) -> None:
        where, having, _ = self.resolver.resolve_query(None)
        assert where is None
        assert having is None

    def test_id_query_normalizes_dashes(self) -> None:
        """Dashed UUIDs in id: filters are normalized to dashless hex before sending to Snuba."""
        where, having, _ = self.resolver.resolve_query("id:f13343d4-6625-40d0-946f-f5b4d564c642")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.item_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )
        assert having is None

    def test_id_query_dashless_unchanged(self) -> None:
        """Already-dashless hex IDs pass through normalization unchanged."""
        where, having, _ = self.resolver.resolve_query("id:f13343d4662540d0946ff5b4d564c642")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.item_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )
        assert having is None

    def test_trace_query_normalizes_dashes(self) -> None:
        """Dashed UUIDs in trace: filters are normalized to dashless hex."""
        where, having, _ = self.resolver.resolve_query("trace:f13343d4-6625-40d0-946f-f5b4d564c642")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.trace_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )
        assert having is None

    def test_id_in_filter_normalizes_dashes(self) -> None:
        """Dashed UUIDs in id:[...] IN filters are normalized."""
        where, having, _ = self.resolver.resolve_query(
            "id:[f13343d4-6625-40d0-946f-f5b4d564c642,b802415f-7531-431c-aa27-f5c0bf923302]"
        )
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.item_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_IN,
                value=AttributeValue(
                    val_str_array=StrArray(
                        values=[
                            "f13343d4662540d0946ff5b4d564c642",
                            "b802415f7531431caa27f5c0bf923302",
                        ]
                    )
                ),
            )
        )
        assert having is None

    def test_internal_name_resolves_with_normalizer(self) -> None:
        """Using the internal name 'sentry.item_id' resolves to the same definition as 'id'
        with the correct validator and normalizer, so dashed UUIDs are normalized."""
        where, having, _ = self.resolver.resolve_query(
            "sentry.item_id:f13343d4-6625-40d0-946f-f5b4d564c642"
        )
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.item_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )
        assert having is None

    def test_span_id_query(self) -> None:
        where, having, _ = self.resolver.resolve_query("span_id:9dd6c84c33259a6d")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.span_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="9dd6c84c33259a6d"),
            )
        )
        assert having is None

    def test_parent_span_id_query(self) -> None:
        """Older SDKs send the emitting span as an attribute instead of the log's span_id field."""
        where, having, _ = self.resolver.resolve_query("trace.parent_span_id:9dd6c84c33259a6d")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(
                    name="sentry.trace.parent_span_id", type=AttributeKey.Type.TYPE_STRING
                ),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="9dd6c84c33259a6d"),
            )
        )
        assert having is None

    def test_regex_query(self) -> None:
        where, having, _ = self.regex_resolver.resolve_query("message://^ERROR//")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_REGEXP,
                value=AttributeValue(val_str="^ERROR"),
            )
        )
        assert having is None

    def test_regex_query_negated(self) -> None:
        where, having, _ = self.regex_resolver.resolve_query("!message://^ERROR//")
        assert where == TraceItemFilter(
            not_filter=NotFilter(
                filters=[
                    TraceItemFilter(
                        comparison_filter=ComparisonFilter(
                            key=AttributeKey(
                                name="sentry.body", type=AttributeKey.Type.TYPE_STRING
                            ),
                            op=ComparisonFilter.OP_REGEXP,
                            value=AttributeValue(val_str="^ERROR"),
                        )
                    )
                ]
            )
        )
        assert having is None

    def test_regex_query_on_an_attribute(self) -> None:
        where, having, _ = self.regex_resolver.resolve_query("foo://ba[rz]//")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="foo", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_REGEXP,
                value=AttributeValue(val_str="ba[rz]"),
            )
        )
        assert having is None

    def test_regex_query_keeps_the_pattern_verbatim(self) -> None:
        """Regex metacharacters must not be rewritten the way wildcard patterns are."""
        where, _, _ = self.regex_resolver.resolve_query("message://a*b%c_d\\*e//")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_REGEXP,
                value=AttributeValue(val_str="a*b%c_d\\*e"),
            )
        )

    def test_wildcard_list_query_ignores_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query("message:[*Foo*,*bar*]")
        assert where == TraceItemFilter(
            or_filter=OrFilter(
                filters=[
                    TraceItemFilter(
                        comparison_filter=ComparisonFilter(
                            key=AttributeKey(
                                name="sentry.body", type=AttributeKey.Type.TYPE_STRING
                            ),
                            op=ComparisonFilter.OP_LIKE,
                            value=AttributeValue(val_str=pattern),
                            ignore_case=True,
                        )
                    )
                    for pattern in ["%Foo%", "%bar%"]
                ]
            )
        )

    def test_negated_wildcard_list_query_ignores_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query("!message:[*Foo*,*bar*]")
        assert where == TraceItemFilter(
            and_filter=AndFilter(
                filters=[
                    TraceItemFilter(
                        comparison_filter=ComparisonFilter(
                            key=AttributeKey(
                                name="sentry.body", type=AttributeKey.Type.TYPE_STRING
                            ),
                            op=ComparisonFilter.OP_NOT_LIKE,
                            value=AttributeValue(val_str=pattern),
                            ignore_case=True,
                        )
                    )
                    for pattern in ["%Foo%", "%bar%"]
                ]
            )
        )

    def test_regex_query_is_case_insensitive_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(organization=self.organization, case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query("message://^[A-Z]rror//")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_REGEXP,
                value=AttributeValue(val_str="(?i)^[A-Z]rror"),
            )
        )

    def test_string_query_ignores_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query("message:Deleted")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="Deleted"),
                ignore_case=True,
            )
        )

    def test_trace_query_does_not_ignore_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query("trace:F13343D4-6625-40D0-946F-F5B4D564C642")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.trace_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )

    def test_internal_trace_id_query_does_not_ignore_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query("sentry.trace_id:F13343D4-6625-40D0-946F-F5B4D564C642")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.trace_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )

    def test_negated_trace_query_does_not_ignore_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query("!trace:f13343d4662540d0946ff5b4d564c642")
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.trace_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_NOT_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )

    def test_id_in_filter_does_not_ignore_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query(
            "id:[f13343d4662540d0946ff5b4d564c642,b802415f7531431caa27f5c0bf923302]"
        )
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.item_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_IN,
                value=AttributeValue(
                    val_str_array=StrArray(
                        values=[
                            "f13343d4662540d0946ff5b4d564c642",
                            "b802415f7531431caa27f5c0bf923302",
                        ]
                    )
                ),
            )
        )

    def test_id_not_in_filter_does_not_ignore_case_when_requested(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(case_insensitive=True),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        where, _, _ = resolver.resolve_query(
            "!id:[f13343d4662540d0946ff5b4d564c642,b802415f7531431caa27f5c0bf923302]"
        )
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.item_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_NOT_IN,
                value=AttributeValue(
                    val_str_array=StrArray(
                        values=[
                            "f13343d4662540d0946ff5b4d564c642",
                            "b802415f7531431caa27f5c0bf923302",
                        ]
                    )
                ),
            )
        )

    def test_regex_query_raises_when_the_key_is_backed_by_a_filter_alias(self) -> None:
        with pytest.raises(InvalidSearchQuery) as err:
            self.regex_resolver.resolve_query("release://^1\\.2//")
        assert str(err.value) == "Cannot use regular expressions with release"

    def test_regex_query_raises_when_the_key_is_backed_by_a_virtual_column(self) -> None:
        with pytest.raises(InvalidSearchQuery) as err:
            self.regex_resolver.resolve_query("project://^sen//")
        assert str(err.value) == "Cannot use regular expressions with project"

    def test_regex_query_raises_on_a_virtual_column_in_a_timeseries_request(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(organization=self.organization, granularity_secs=60),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )
        with pytest.raises(InvalidSearchQuery) as err:
            resolver.resolve_query("project://^sen//")
        assert str(err.value) == "Cannot use regular expressions with project"

    def test_regex_query_raises_when_the_attribute_is_not_a_string(self) -> None:
        with pytest.raises(InvalidSearchQuery) as err:
            self.regex_resolver.resolve_query("tags[foo,boolean]://tru.//")
        assert "not a string attribute" in str(err.value)

    def test_regex_value_is_a_literal_when_the_dataset_is_spans(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(organization=self.organization),
            config=SearchResolverConfig(),
            definitions=SPAN_DEFINITIONS,
        )

        regex_shaped, _, _ = resolver.resolve_query("span.op://^db//")
        quoted, _, _ = resolver.resolve_query('span.op:"//^db//"')

        assert regex_shaped == quoted

    def test_internal_trace_id_resolves_with_normalizer(self) -> None:
        """Using the internal name 'sentry.trace_id' resolves with normalizer."""
        where, having, _ = self.resolver.resolve_query(
            "sentry.trace_id:f13343d4-6625-40d0-946f-f5b4d564c642"
        )
        assert where == TraceItemFilter(
            comparison_filter=ComparisonFilter(
                key=AttributeKey(name="sentry.trace_id", type=AttributeKey.Type.TYPE_STRING),
                op=ComparisonFilter.OP_EQUALS,
                value=AttributeValue(val_str="f13343d4662540d0946ff5b4d564c642"),
            )
        )
        assert having is None

    def test_wildcard_on_virtual_column_rejected(self) -> None:
        with pytest.raises(InvalidSearchQuery, match="Cannot use wildcards with project"):
            self.resolver.resolve_query("project:*sen*")

    def test_wildcard_on_virtual_column_rejected_for_timeseries_request(self) -> None:
        resolver = SearchResolver(
            params=SnubaParams(granularity_secs=60),
            config=SearchResolverConfig(),
            definitions=OURLOG_DEFINITIONS,
        )

        with pytest.raises(InvalidSearchQuery, match="Cannot use wildcards with project"):
            resolver.resolve_query("project:*sen*")


def test_count_default_argument() -> None:
    resolver = SearchResolver(
        params=SnubaParams(), config=SearchResolverConfig(), definitions=OURLOG_DEFINITIONS
    )
    resolved_column, virtual_context = resolver.resolve_column("count()")
    assert resolved_column.proto_definition == AttributeAggregation(
        aggregate=Function.FUNCTION_COUNT,
        key=AttributeKey(name="sentry.project_id", type=AttributeKey.Type.TYPE_INT),
        label="count()",
        extrapolation_mode=ExtrapolationMode.EXTRAPOLATION_MODE_SAMPLE_WEIGHTED,
    )
    assert virtual_context == [None]


@pytest.mark.parametrize(
    "function_name,proto_function",
    [
        ("count", Function.FUNCTION_COUNT),
        ("sum", Function.FUNCTION_SUM),
        ("avg", Function.FUNCTION_AVG),
        ("p50", Function.FUNCTION_P50),
        ("p75", Function.FUNCTION_P75),
        ("p90", Function.FUNCTION_P90),
        ("p95", Function.FUNCTION_P95),
        ("p99", Function.FUNCTION_P99),
        ("max", Function.FUNCTION_MAX),
        ("min", Function.FUNCTION_MIN),
    ],
)
def test_monoid_functions(function_name: str, proto_function: Function.ValueType) -> None:
    resolver = SearchResolver(
        params=SnubaParams(), config=SearchResolverConfig(), definitions=OURLOG_DEFINITIONS
    )
    for attr, proto_attr, proto_type in (
        ("severity_number", "sentry.severity_number", AttributeKey.Type.TYPE_INT),
        ("tags[user_attribute,number]", "user_attribute", AttributeKey.Type.TYPE_DOUBLE),
    ):
        resolved_column, virtual_context = resolver.resolve_column(f"{function_name}({attr})")
        assert resolved_column.proto_definition == AttributeAggregation(
            aggregate=proto_function,
            key=AttributeKey(name=proto_attr, type=proto_type),
            label=f"{function_name}({attr})",
            extrapolation_mode=ExtrapolationMode.EXTRAPOLATION_MODE_SAMPLE_WEIGHTED,
        )
        assert virtual_context == [None]


@pytest.mark.parametrize(
    "test_case",
    [
        {
            "attribute_definition": OURLOG_DEFINITIONS.columns["observed_timestamp"],
            "search_term": 1234567890,
            "expected_value": AttributeValue(val_str="1234567890.0"),
            "expected_search_proto_type": AttributeKey.Type.TYPE_STRING,
        },
        {
            "attribute_definition": OURLOG_DEFINITIONS.columns["observed_timestamp"],
            "search_term": "1111111111",
            "expected_value": AttributeValue(val_str="1111111111.0"),
            "expected_search_proto_type": AttributeKey.Type.TYPE_STRING,
        },
        {
            "attribute_definition": OURLOG_DEFINITIONS.columns["payload_size"],
            "search_term": 1337,
            "expected_value": AttributeValue(val_double=1337),
            "expected_search_proto_type": AttributeKey.Type.TYPE_DOUBLE,
        },
    ],
)
def test_attribute_search(test_case: dict[str, Any]) -> None:
    attribute_definition = test_case["attribute_definition"]
    search_term = test_case["search_term"]
    expected_value = test_case["expected_value"]
    expected_search_proto_type = test_case["expected_search_proto_type"]
    attribute_alias = attribute_definition.public_alias
    resolver = SearchResolver(
        params=SnubaParams(), config=SearchResolverConfig(), definitions=OURLOG_DEFINITIONS
    )
    query = f"{attribute_alias}:{search_term}"
    where, having, _ = resolver.resolve_query(query)

    assert where == TraceItemFilter(
        comparison_filter=ComparisonFilter(
            key=AttributeKey(
                name=attribute_definition.internal_name, type=expected_search_proto_type
            ),
            op=ComparisonFilter.OP_EQUALS,
            value=expected_value,
        )
    )
    assert having is None


CROSS_ATTRIBUTE_FEATURE = "organizations:ourlogs-cross-attribute-searches"


def cross_attribute_resolver(
    definitions: ColumnDefinitions = OURLOG_DEFINITIONS, case_insensitive: bool = False
) -> SearchResolver:
    return SearchResolver(
        params=SnubaParams(
            organization=Organization(id=1, slug="org-slug"), case_insensitive=case_insensitive
        ),
        config=SearchResolverConfig(),
        definitions=definitions,
    )


def any_attribute(
    op: AnyAttributeFilter.Op.ValueType, value: AttributeValue, ignore_case: bool = False
) -> TraceItemFilter:
    return TraceItemFilter(
        any_attribute_filter=AnyAttributeFilter(op=op, value=value, ignore_case=ignore_case)
    )


@pytest.mark.parametrize(
    ["query", "expected"],
    [
        pytest.param(
            "*:foo",
            any_attribute(AnyAttributeFilter.OP_EQUALS, AttributeValue(val_str="foo")),
            id="equals",
        ),
        pytest.param(
            "!*:foo",
            any_attribute(AnyAttributeFilter.OP_NOT_EQUALS, AttributeValue(val_str="foo")),
            id="not equals",
        ),
        pytest.param(
            "*:>5",
            any_attribute(AnyAttributeFilter.OP_EQUALS, AttributeValue(val_str=">5")),
            id="operator sign",
        ),
        pytest.param(
            "*:!=foo",
            any_attribute(AnyAttributeFilter.OP_EQUALS, AttributeValue(val_str="!=foo")),
            id="not equals sign",
        ),
        pytest.param(
            "!*:<=foo",
            any_attribute(AnyAttributeFilter.OP_NOT_EQUALS, AttributeValue(val_str="<=foo")),
            id="negated operator sign",
        ),
        pytest.param(
            "*:>*foo*",
            any_attribute(AnyAttributeFilter.OP_LIKE, AttributeValue(val_str=">%foo%")),
            id="wildcard after an operator sign",
        ),
        pytest.param(
            '*:"foo bar"',
            any_attribute(AnyAttributeFilter.OP_EQUALS, AttributeValue(val_str="foo bar")),
            id="quoted",
        ),
        pytest.param(
            "*:foo\\*bar",
            any_attribute(AnyAttributeFilter.OP_EQUALS, AttributeValue(val_str="foo*bar")),
            id="escaped asterisk",
        ),
        pytest.param(
            "*:*foo%_*",
            any_attribute(AnyAttributeFilter.OP_LIKE, AttributeValue(val_str="%foo\\%\\_%")),
            id="wildcard",
        ),
        pytest.param(
            "!*:*foo*",
            any_attribute(AnyAttributeFilter.OP_NOT_LIKE, AttributeValue(val_str="%foo%")),
            id="negated wildcard",
        ),
        pytest.param(
            "*:[foo, bar]",
            any_attribute(
                AnyAttributeFilter.OP_IN,
                AttributeValue(val_str_array=StrArray(values=["foo", "bar"])),
            ),
            id="list",
        ),
        pytest.param(
            "!*:[foo, bar]",
            any_attribute(
                AnyAttributeFilter.OP_NOT_IN,
                AttributeValue(val_str_array=StrArray(values=["foo", "bar"])),
            ),
            id="negated list",
        ),
        pytest.param(
            "*:[*foo*, bar]",
            TraceItemFilter(
                or_filter=OrFilter(
                    filters=[
                        any_attribute(AnyAttributeFilter.OP_LIKE, AttributeValue(val_str="%foo%")),
                        any_attribute(AnyAttributeFilter.OP_LIKE, AttributeValue(val_str="bar")),
                    ]
                )
            ),
            id="wildcard list",
        ),
        pytest.param(
            "!*:[*foo*, bar]",
            TraceItemFilter(
                and_filter=AndFilter(
                    filters=[
                        any_attribute(
                            AnyAttributeFilter.OP_NOT_LIKE, AttributeValue(val_str="%foo%")
                        ),
                        any_attribute(
                            AnyAttributeFilter.OP_NOT_LIKE, AttributeValue(val_str="bar")
                        ),
                    ]
                )
            ),
            id="negated wildcard list",
        ),
        pytest.param(
            "*://^foo\\d+//",
            TraceItemFilter(
                any_attribute_filter=AnyAttributeFilter(
                    op=AnyAttributeFilter.OP_REGEXP, value=AttributeValue(val_str="^foo\\d+")
                )
            ),
            id="regex",
        ),
        pytest.param(
            "!*://^foo//",
            TraceItemFilter(
                not_filter=NotFilter(
                    filters=[
                        TraceItemFilter(
                            any_attribute_filter=AnyAttributeFilter(
                                op=AnyAttributeFilter.OP_REGEXP,
                                value=AttributeValue(val_str="^foo"),
                            )
                        )
                    ]
                )
            ),
            id="negated regex",
        ),
    ],
)
def test_resolves_a_cross_attribute_term_when_the_feature_is_enabled(
    query: str, expected: TraceItemFilter
) -> None:
    resolver = cross_attribute_resolver()

    with with_feature(CROSS_ATTRIBUTE_FEATURE):
        where, having, contexts = resolver.resolve_query(query)

    assert (where, having, contexts) == (expected, None, [None])


@pytest.mark.parametrize(
    ["query", "expected"],
    [
        pytest.param(
            "*:foo",
            any_attribute(
                AnyAttributeFilter.OP_EQUALS, AttributeValue(val_str="foo"), ignore_case=True
            ),
            id="equals",
        ),
        pytest.param(
            "*:*foo*",
            any_attribute(
                AnyAttributeFilter.OP_LIKE, AttributeValue(val_str="%foo%"), ignore_case=True
            ),
            id="wildcard",
        ),
        pytest.param(
            "!*:[foo, bar]",
            any_attribute(
                AnyAttributeFilter.OP_NOT_IN,
                AttributeValue(val_str_array=StrArray(values=["foo", "bar"])),
                ignore_case=True,
            ),
            id="negated list",
        ),
        pytest.param(
            "*://^[A-Z]\\D//",
            TraceItemFilter(
                any_attribute_filter=AnyAttributeFilter(
                    op=AnyAttributeFilter.OP_REGEXP,
                    value=AttributeValue(val_str="(?i)^[A-Z]\\D"),
                )
            ),
            id="regex",
        ),
    ],
)
def test_resolves_a_cross_attribute_term_ignoring_case_when_requested(
    query: str, expected: TraceItemFilter
) -> None:
    resolver = cross_attribute_resolver(case_insensitive=True)

    with with_feature(CROSS_ATTRIBUTE_FEATURE):
        where, _, _ = resolver.resolve_query(query)

    assert where == expected


def test_resolves_a_cross_attribute_term_alongside_other_filters() -> None:
    resolver = cross_attribute_resolver()

    with with_feature(CROSS_ATTRIBUTE_FEATURE):
        where, _, _ = resolver.resolve_query("*:*timeout* (severity:error OR !*:retry)")

    assert where == TraceItemFilter(
        and_filter=AndFilter(
            filters=[
                any_attribute(AnyAttributeFilter.OP_LIKE, AttributeValue(val_str="%timeout%")),
                TraceItemFilter(
                    or_filter=OrFilter(
                        filters=[
                            TraceItemFilter(
                                comparison_filter=ComparisonFilter(
                                    key=AttributeKey(
                                        name="sentry.severity_text",
                                        type=AttributeKey.Type.TYPE_STRING,
                                    ),
                                    op=ComparisonFilter.OP_EQUALS,
                                    value=AttributeValue(val_str="error"),
                                )
                            ),
                            any_attribute(
                                AnyAttributeFilter.OP_NOT_EQUALS, AttributeValue(val_str="retry")
                            ),
                        ]
                    )
                ),
            ]
        )
    )


def test_checks_the_cross_attribute_feature_with_the_requesting_user_as_actor() -> None:
    organization = Organization(id=1, slug="org-slug")
    user = RpcUser(id=7, email="user@example.com")
    resolver = SearchResolver(
        params=SnubaParams(organization=organization, user=user),
        config=SearchResolverConfig(),
        definitions=OURLOG_DEFINITIONS,
    )

    with mock.patch.object(features, "has", return_value=True) as has:
        where, _, _ = resolver.resolve_query("*:foo")

    assert has.call_args_list == [mock.call(CROSS_ATTRIBUTE_FEATURE, organization, actor=user)]
    assert where == any_attribute(AnyAttributeFilter.OP_EQUALS, AttributeValue(val_str="foo"))


@pytest.mark.parametrize(
    ["query", "expected_pattern"],
    [
        pytest.param("*:foo", "%:foo", id="equals"),
        pytest.param("!*:[foo, bar]", "%!%:[foo, bar]%", id="negated list"),
        pytest.param("*://^foo//", "%://^foo//", id="regex"),
    ],
)
def test_resolves_a_cross_attribute_term_as_free_text_when_the_feature_is_disabled(
    query: str, expected_pattern: str
) -> None:
    resolver = cross_attribute_resolver()

    where, _, _ = resolver.resolve_query(query)

    assert where == TraceItemFilter(
        comparison_filter=ComparisonFilter(
            key=AttributeKey(name="sentry.body", type=AttributeKey.Type.TYPE_STRING),
            op=ComparisonFilter.OP_LIKE,
            value=AttributeValue(val_str=expected_pattern),
        )
    )


def test_resolves_a_cross_attribute_term_as_free_text_when_the_dataset_is_spans() -> None:
    with with_feature(CROSS_ATTRIBUTE_FEATURE):
        enabled, _, _ = cross_attribute_resolver(SPAN_DEFINITIONS).resolve_query("*:foo")
    disabled, _, _ = cross_attribute_resolver(SPAN_DEFINITIONS).resolve_query("*:foo")

    assert enabled == disabled


def test_collects_the_cross_attribute_key_as_a_term_when_the_feature_is_enabled() -> None:
    resolver = cross_attribute_resolver()

    with with_feature(CROSS_ATTRIBUTE_FEATURE):
        terms = resolver.collect_terms(resolver.parse_search_query("*:foo severity:error"))

    assert terms == ["*", "severity"]
