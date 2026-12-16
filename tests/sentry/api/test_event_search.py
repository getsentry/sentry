import datetime
import os
from collections.abc import Collection, Sequence
from datetime import timedelta
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from django.test import SimpleTestCase
from django.utils import timezone

from sentry.api.event_search import (
    CROSS_ATTRIBUTE_KEY,
    MAX_REGEX_FILTERS_PER_QUERY,
    MAX_REGEX_PATTERN_LENGTH,
    AggregateFilter,
    AggregateKey,
    ParenExpression,
    SearchConfig,
    SearchFilter,
    SearchKey,
    SearchValue,
    _RecursiveList,
    add_leading_wildcard,
    add_trailing_wildcard,
    default_config,
    flatten,
    gen_wildcard_value,
    parse_search_query,
    translate_wildcard_as_clickhouse_pattern,
)
from sentry.constants import MODULE_ROOT
from sentry.exceptions import (
    IncompatibleMetricsQuery,
    InvalidFunctionArgumentQuery,
    InvalidSearchQuery,
    SearchQueryParseError,
)
from sentry.search.events.constants import (
    TEAM_KEY_TRANSACTION_ALIAS,
    WILDCARD_OPERATOR_MAP,
    WILDCARD_UNICODE,
)
from sentry.search.utils import parse_datetime_string, parse_duration, parse_numeric_value
from sentry.testutils.helpers.datetime import freeze_time
from sentry.utils import json

fixture_path = "fixtures/search-syntax"
abs_fixtures_path = os.path.join(MODULE_ROOT, os.pardir, os.pardir, fixture_path)


def register_fixture_tests(cls: type[object], skipped: Collection[str]) -> None:
    """
    Registers test fixtures onto a class with a run_test_case method
    """

    def assign_test_case(name: str, tests: list[dict[str, Any]]) -> None:
        if name in skipped:
            return

        def runner(
            self: Any,
        ) -> None:
            for case in tests:
                self.run_test_case(name, case)

        setattr(cls, f"test_{name}", runner)

    for file in (f for f in os.listdir(abs_fixtures_path)):
        name = file[: len(".json") * -1]

        with open(os.path.join(abs_fixtures_path, file)) as fp:
            tests = json.load(fp)
        assign_test_case(name, tests)


def result_transformer(
    result: list[dict[str, Any]],
) -> list[Any]:
    """
    This is used to translate the expected token results from the format used
    in the JSON test data (which is more close to the lossless frontend AST) to
    the backend version, which is much more lossy (meaning spaces, and other
    un-important syntax is removed).

    This includes various transformations (which are tested elsewhere) that are
    done in the SearchVisitor.
    """

    def node_visitor(token: dict[str, Any]) -> Any:
        if token["type"] == "spaces":
            return None

        if token["type"] == "filter":
            # Filters with an invalid reason raises to signal to the test
            # runner that we should expect this exception
            if token.get("invalid"):
                raise InvalidSearchQuery(token["invalid"]["reason"])

            # A regex filter carries its operator in the `//` delimiters rather than a
            # leading operator, so the backend records it as a plain (in)equality against
            # a pattern value
            if token["operator"] == "//":
                return SearchFilter(
                    node_visitor(token["key"]),
                    "!=" if token["negated"] else "=",
                    SearchValue(
                        raw_value=token["value"]["value"], use_raw_value=True, is_regex=True
                    ),
                )

            # Transform the operator to match for list values
            if token["value"]["type"] in ["valueTextList", "valueNumberList"]:
                operator = "NOT IN" if token["negated"] else "IN"
            else:
                # Negate the operator if the filter is negated to match
                operator = token["operator"] or "="
                operator = f"!{operator}" if token["negated"] else operator

            key = node_visitor(token["key"])
            value = node_visitor(token["value"])

            if token["filter"] == "boolean" and token["negated"]:
                operator = "="
                value = SearchValue(raw_value=1 if value.raw_value == 0 else 0)

            return SearchFilter(key, operator, value)

        if token["type"] == "keySimple":
            return SearchKey(name=token["value"])

        if token["type"] == "keyExplicitTag":
            return SearchKey(name=f"tags[{token['key']['value']}]")

        if token["type"] == "keyExplicitStringTag":
            return SearchKey(name=f"tags[{token['key']['value']},string]")

        if token["type"] == "keyExplicitNumberTag":
            return SearchKey(name=f"tags[{token['key']['value']},number]")

        if token["type"] == "keyExplicitBooleanTag":
            return SearchKey(name=f"tags[{token['key']['value']},boolean]")

        if token["type"] == "keyExplicitArrayTag":
            return SearchKey(name=f"tags[{token['key']['value']},array]")

        if token["type"] == "keyArrayIncludes":
            # The `[*]` membership suffix carries the operation, not the key
            # name, so the backend key drops it and resolves to the inner
            # (array tag or simple) key, matching visit_array_includes_key.
            return node_visitor(token["key"])

        if token["type"] == "keyExplicitFlag":
            return SearchKey(name=f"flags[{token['key']['value']}]")

        if token["type"] == "keyExplicitStringFlag":
            return SearchKey(name=f"flags[{token['key']['value']},string]")

        if token["type"] == "keyExplicitNumberFlag":
            return SearchKey(name=f"flags[{token['key']['value']},number]")

        if token["type"] == "keyAggregate":
            name = node_visitor(token["name"]).name
            # Consistent join aggregate function parameters
            args = ", ".join(arg["value"]["value"] for arg in token["args"]["args"])
            return AggregateKey(name=f"{name}({args})")

        if token["type"] == "valueText":
            # Normalize values by removing the escaped quotes
            value = token["value"].replace('\\"', '"')
            return SearchValue(raw_value=value)

        if token["type"] == "valueNumber":
            return SearchValue(raw_value=parse_numeric_value(token["value"], token["unit"]))

        if token["type"] == "valueTextList":
            return SearchValue(raw_value=[item["value"]["value"] for item in token["items"]])

        if token["type"] == "valueNumberList":
            return SearchValue(
                raw_value=[
                    parse_numeric_value(item["value"]["value"], item["value"]["unit"])
                    for item in token["items"]
                ]
            )

        if token["type"] == "valueIso8601Date":
            return SearchValue(raw_value=parse_datetime_string(token["value"]))

        if token["type"] == "valueDuration":
            return SearchValue(raw_value=parse_duration(token["value"], token["unit"]))

        if token["type"] == "valueRelativeDate":
            return SearchValue(raw_value=parse_duration(token["value"], token["unit"]))

        if token["type"] == "valueBoolean":
            return SearchValue(raw_value=int(token["value"].lower() in ("1", "true")))

        if token["type"] == "freeText":
            if token["quoted"]:
                # Normalize quotes
                value = token["value"].replace('\\"', '"')
            else:
                # Normalize spacing
                value = token["value"].strip(" ")

            if value == "":
                return None

            return SearchFilter(
                key=SearchKey(name="message"),
                operator="=",
                value=SearchValue(raw_value=value),
            )

    return [token for token in map(node_visitor, result) if token is not None]


# Frontend SearchConfig option -> backend SearchConfig field. Only options whose two
# implementations are meant to agree belong here; a fixture naming anything else has to
# either be given a mapping or be listed in `shared_tests_skipped`.
SHARED_CONFIG_OPTIONS = {
    "allowCrossAttribute": "allow_cross_attribute",
    "allowRegex": "allow_regex",
}


def build_config(additional_config: dict[str, object] | None) -> SearchConfig:
    if not additional_config:
        return default_config

    unmapped = sorted(set(additional_config) - set(SHARED_CONFIG_OPTIONS))
    if unmapped:
        raise AssertionError(
            f"No backend SearchConfig equivalent for {unmapped}. Add it to "
            f"SHARED_CONFIG_OPTIONS, or skip the fixture in shared_tests_skipped."
        )

    return SearchConfig.create_from(
        default_config,
        **{SHARED_CONFIG_OPTIONS[key]: value for key, value in additional_config.items()},
    )


class ParseSearchQueryTest(SimpleTestCase):
    """
    All test cases in this class are dynamically defined via the test fixtures
    which are shared with the frontend.

    See the `assign_test_case` function.
    """

    def run_test_case(self, name: str, case: dict[str, Any]) -> None:
        expected = None
        expect_error = None

        query = case["query"]
        config = build_config(case.get("additionalConfig"))

        # We include the path to the test data in the case of failure
        path = os.path.join(fixture_path, f"{name}.json")
        failure_help = f'Mismatch for query "{query}"\nExpected test data located in {path}'

        # Generically bad search query that is marked to raise an error
        if case.get("raisesError"):
            expect_error = True

        try:
            test_case = case["result"]
            expected = result_transformer(test_case)

            # If we have a wildcard operator in the query, we need to replace the
            # expected result value without the wildcard operator, this is because the
            # backend does a translation from the unicode wildcard to the regular
            # asterisk wildcard
            if "Contains" in query or "EndsWith" in query:
                leading_op = "="
                leading_wildcard_value: str | list[str] | None = None
                if test_case[1]["filter"] == "text":
                    leading_op = "!=" if test_case[1]["negated"] else "="
                    leading_wildcard_value = add_leading_wildcard(expected[0].value.raw_value)

                elif test_case[1]["filter"] == "textIn":
                    leading_op = "NOT IN" if test_case[1]["negated"] else "IN"
                    leading_wildcard_value = list(
                        map(
                            lambda x: add_leading_wildcard(x),
                            expected[0].value.raw_value,
                        )
                    )

                new_search_value = expected[0].value._replace(raw_value=leading_wildcard_value)
                expected = [SearchFilter(expected[0].key, leading_op, new_search_value)]

            if "Contains" in query or "StartsWith" in query:
                trailing_op = "="
                trailing_wildcard_value: str | list[str] | None = None
                if test_case[1]["filter"] == "text":
                    trailing_op = "!=" if test_case[1]["negated"] else "="
                    trailing_wildcard_value = add_trailing_wildcard(expected[0].value.raw_value)

                elif test_case[1]["filter"] == "textIn":
                    trailing_op = "NOT IN" if test_case[1]["negated"] else "IN"
                    trailing_wildcard_value = list(
                        map(
                            lambda x: add_trailing_wildcard(x),
                            expected[0].value.raw_value,
                        )
                    )

                new_search_value = expected[0].value._replace(raw_value=trailing_wildcard_value)
                expected = [SearchFilter(expected[0].key, trailing_op, new_search_value)]

        except InvalidSearchQuery:
            # If our expected result will raise an InvalidSearchQuery from one
            # of the filters we handle that here
            expect_error = True

        if expect_error:
            with pytest.raises(InvalidSearchQuery):
                parse_search_query(query, config=config)
            return

        assert parse_search_query(query, config=config) == expected, failure_help


# Shared test cases which should not be run. Usually because we have a test
# case in ParseSearchQueryBackendTest that covers something that differs
# between the backend and frontend parser.
shared_tests_skipped = [
    "rel_time_filter",
    "aggregate_rel_time_filter",
    "specific_time_filter",
    "timestamp_rollup",
    "has_tag",
    "not_has_tag",
    "supported_tags",
    "invalid_aggregate_column_with_duration_filter",
    "invalid_numeric_aggregate_filter",
    "disallow_wildcard_filter",
    "regex_empty_pattern",
]

register_fixture_tests(ParseSearchQueryTest, shared_tests_skipped)


@pytest.mark.parametrize(
    ("value", "expected"),
    (
        pytest.param([], [], id="noop"),
        pytest.param([1, 2, 3], [1, 2, 3], id="flat"),
        pytest.param([[1], [2]], [1, 2], id="nested"),
        # technically this isn't supported by the annotations but it works
        pytest.param([[1], 2], [1, 2], id="staggered"),
        pytest.param([1, [2]], [1, 2], id="staggered reversed"),
    ),
)
def test_flatten(value: _RecursiveList[int], expected: list[int]) -> None:
    assert flatten(value) == expected


class ParseSearchQueryBackendTest(SimpleTestCase):
    """
    These test cases cannot be represented by the test data used to drive the
    ParseSearchQueryTest.
    """

    def test_key_remapping(self) -> None:
        config = SearchConfig(key_mappings={"target_value": ["someValue", "legacy-value"]})

        assert parse_search_query(
            "someValue:123 legacy-value:456 normal_value:hello", config=config
        ) == [
            SearchFilter(
                key=SearchKey(name="target_value"), operator="=", value=SearchValue("123")
            ),
            SearchFilter(
                key=SearchKey(name="target_value"), operator="=", value=SearchValue("456")
            ),
            SearchFilter(
                key=SearchKey(name="normal_value"), operator="=", value=SearchValue("hello")
            ),
        ]

    def test_bare_duration_treated_as_tag(self) -> None:
        """Bare `duration:>3s` is not a duration key — it should parse as a text
        filter so that column resolution sends it to `tags[duration]` instead of
        the internal ClickHouse `duration` column (which would cause a
        type-mismatch 500)."""
        assert parse_search_query("duration:>3s") == [
            SearchFilter(
                key=SearchKey(name="duration"),
                operator="=",
                value=SearchValue(">3s"),
            ),
        ]

    def test_paren_expression(self) -> None:
        assert parse_search_query("(x:1 OR y:1) AND z:1") == [
            ParenExpression(
                children=[
                    SearchFilter(
                        key=SearchKey(name="x"), operator="=", value=SearchValue(raw_value="1")
                    ),
                    "OR",
                    SearchFilter(
                        key=SearchKey(name="y"), operator="=", value=SearchValue(raw_value="1")
                    ),
                ]
            ),
            "AND",
            SearchFilter(key=SearchKey(name="z"), operator="=", value=SearchValue(raw_value="1")),
        ]

    def test_conditional_aggregate_query_argument(self) -> None:
        for predicate in [
            "x:1 AND (y:2 OR z:3)",
            'span.description:"hello world"',
            'gen_ai.tool.name:["search docs",calculator]',
            r'span.description:"say \"hello\""',
        ]:
            assert parse_search_query(f"count_if(`{predicate}`,span.duration):>0") == [
                AggregateFilter(
                    key=AggregateKey(f"count_if(`{predicate}`, span.duration)"),
                    operator=">",
                    value=SearchValue(0.0),
                )
            ]

    def test_paren_expression_of_empty_string(self) -> None:
        assert parse_search_query('("")') == parse_search_query('""') == []

    def test_paren_expression_with_bool_disabled(self) -> None:
        config = SearchConfig.create_from(default_config, allow_boolean=False)
        ret = parse_search_query("( x:1 )", config=config)
        assert ret == [
            SearchFilter(
                key=SearchKey(name="message"), operator="=", value=SearchValue(raw_value="( x:1 )")
            )
        ]

    def test_paren_expression_to_query_string(self) -> None:
        (val,) = parse_search_query("(has:1 random():<5)")
        assert isinstance(val, ParenExpression)
        assert val.to_query_string() == "(has:=1 random():<5.0)"

    def test_bool_operator_with_bool_disabled(self) -> None:
        config = SearchConfig.create_from(default_config, allow_boolean=False)
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("x:1 OR y:1", config=config)
        (msg,) = excinfo.value.args
        assert msg == (
            'Boolean statements containing "OR" or "AND" are not supported in this search. '
            "To match any of several values for one key, use a list, such as `key:[foo, bar]`"
        )

    def test_wildcard_free_text(self) -> None:
        config = SearchConfig.create_from(default_config, wildcard_free_text=True)
        assert parse_search_query("foo", config=config) == [
            SearchFilter(
                key=SearchKey(name="message"), operator="=", value=SearchValue(raw_value="*foo*")
            )
        ]
        # already wildcarded
        assert parse_search_query("*foo", config=config) == [
            SearchFilter(
                key=SearchKey(name="message"), operator="=", value=SearchValue(raw_value="*foo")
            )
        ]

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_size_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "gigabyte"

        assert parse_search_query("measurements.foo:>5gb measurements.bar:<3pb", config=config) == [
            SearchFilter(
                key=SearchKey(name="measurements.foo"),
                operator=">",
                value=SearchValue(5 * 1000**3),
            ),
            SearchFilter(
                key=SearchKey(name="measurements.bar"),
                operator="<",
                value=SearchValue(3 * 1000**5),
            ),
        ]

    def test_size_field_unrelated_field(self) -> None:
        assert parse_search_query("something:5gb") == [
            SearchFilter(
                key=SearchKey(name="something"), operator="=", value=SearchValue(raw_value="5gb")
            )
        ]

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_ibyte_size_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "gibibyte"

        assert parse_search_query(
            "measurements.foo:>5gib measurements.bar:<3pib", config=config
        ) == [
            SearchFilter(
                key=SearchKey(name="measurements.foo"),
                operator=">",
                value=SearchValue(5 * 1024**3),
            ),
            SearchFilter(
                key=SearchKey(name="measurements.bar"),
                operator="<",
                value=SearchValue(3 * 1024**5),
            ),
        ]

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_aggregate_size_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "gigabyte"

        assert parse_search_query(
            "p50(measurements.foo):>5gb p100(measurements.bar):<3pb", config=config
        ) == [
            SearchFilter(
                key=SearchKey(name="p50(measurements.foo)"),
                operator=">",
                value=SearchValue(5 * 1000**3),
            ),
            SearchFilter(
                key=SearchKey(name="p100(measurements.bar)"),
                operator="<",
                value=SearchValue(3 * 1000**5),
            ),
        ]

    def test_aggregate_empty_quoted_arg(self) -> None:
        assert parse_search_query('p50(""):5') == [
            AggregateFilter(
                key=AggregateKey(name='p50("")'), operator="=", value=SearchValue(raw_value=5.0)
            )
        ]

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_aggregate_ibyte_size_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "gibibyte"

        assert parse_search_query(
            "p50(measurements.foo):>5gib p100(measurements.bar):<3pib", config=config
        ) == [
            SearchFilter(
                key=SearchKey(name="p50(measurements.foo)"),
                operator=">",
                value=SearchValue(5 * 1024**3),
            ),
            SearchFilter(
                key=SearchKey(name="p100(measurements.bar)"),
                operator="<",
                value=SearchValue(3 * 1024**5),
            ),
        ]

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_duration_measurement_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "second"

        assert parse_search_query("measurements.foo:>5s measurements.bar:<3m", config=config) == [
            SearchFilter(
                key=SearchKey(name="measurements.foo"),
                operator=">",
                value=SearchValue(5 * 1000),
            ),
            SearchFilter(
                key=SearchKey(name="measurements.bar"),
                operator="<",
                value=SearchValue(3 * 1000 * 60),
            ),
        ]

    def test_invalid_duration(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("transaction.duration:>1111111111w")
        (msg,) = excinfo.value.args
        assert msg == "1111111111w is too large of a value, the maximum value is 999999999 days"

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_aggregate_duration_measurement_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "minute"

        assert parse_search_query(
            "p50(measurements.foo):>5s p100(measurements.bar):<3m", config=config
        ) == [
            SearchFilter(
                key=SearchKey(name="p50(measurements.foo)"),
                operator=">",
                value=SearchValue(5 * 1000),
            ),
            SearchFilter(
                key=SearchKey(name="p100(measurements.bar)"),
                operator="<",
                value=SearchValue(3 * 1000 * 60),
            ),
        ]

    def test_invalid_aggregate_duration(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("trend_difference():>1111111111w")
        (msg,) = excinfo.value.args
        assert msg == "1111111111w is too large of a value, the maximum value is 999999999 days"

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_numeric_measurement_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "number"

        assert parse_search_query("measurements.foo:>5k measurements.bar:<3m", config=config) == [
            SearchFilter(
                key=SearchKey(name="measurements.foo"),
                operator=">",
                value=SearchValue(5 * 1000),
            ),
            SearchFilter(
                key=SearchKey(name="measurements.bar"),
                operator="<",
                value=SearchValue(3 * 1_000_000),
            ),
        ]

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_currency_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "currency"

        assert parse_search_query("ai.total_cost:>0.5", config=config) == [
            SearchFilter(
                key=SearchKey(name="ai.total_cost"),
                operator=">",
                value=SearchValue(0.5),
            ),
        ]

    @patch("sentry.search.events.builder.base.BaseQueryBuilder.get_field_type")
    def test_aggregate_numeric_measurement_filter(self, mock_type: MagicMock) -> None:
        config = SearchConfig()
        mock_type.return_value = "number"

        assert parse_search_query(
            "p50(measurements.foo):>5k p100(measurements.bar):<3m", config=config
        ) == [
            SearchFilter(
                key=SearchKey(name="p50(measurements.foo)"),
                operator=">",
                value=SearchValue(5 * 1000),
            ),
            SearchFilter(
                key=SearchKey(name="p100(measurements.bar)"),
                operator="<",
                value=SearchValue(3 * 1_000_000),
            ),
        ]

    def test_rel_time_filter(self) -> None:
        now = timezone.now()
        with freeze_time(now):
            assert parse_search_query("time:+7d") == [
                SearchFilter(
                    key=SearchKey(name="time"),
                    operator="<=",
                    value=SearchValue(raw_value=now - timedelta(days=7)),
                )
            ]
            assert parse_search_query("time:-2w") == [
                SearchFilter(
                    key=SearchKey(name="time"),
                    operator=">=",
                    value=SearchValue(raw_value=now - timedelta(days=14)),
                )
            ]
            assert parse_search_query("random:-2w") == [
                SearchFilter(key=SearchKey(name="random"), operator="=", value=SearchValue("-2w"))
            ]

    def test_invalid_rel_time_filter(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query(f"time:+{'1' * 9999}d")
        (msg,) = excinfo.value.args
        assert msg.endswith(" is not a valid datetime query")

    def test_aggregate_rel_time_filter(self) -> None:
        now = timezone.now()
        with freeze_time(now):
            assert parse_search_query("last_seen():+7d") == [
                AggregateFilter(
                    key=AggregateKey(name="last_seen()"),
                    operator="<=",
                    value=SearchValue(raw_value=now - timedelta(days=7)),
                )
            ]
            assert parse_search_query("last_seen():-2w") == [
                AggregateFilter(
                    key=AggregateKey(name="last_seen()"),
                    operator=">=",
                    value=SearchValue(raw_value=now - timedelta(days=14)),
                )
            ]
            assert parse_search_query("random():-2w") == [
                SearchFilter(key=SearchKey(name="random()"), operator="=", value=SearchValue("-2w"))
            ]

    def test_invalid_aggregate_rel_time_filter(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query(f"last_seen():+{'1' * 9999}d")
        (msg,) = excinfo.value.args
        assert msg.endswith(" is not a valid datetime query")

    def test_invalid_date_filter(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("time:>0000-00-00")
        (msg,) = excinfo.value.args
        assert msg == "0000-00-00 is not a valid ISO8601 date query"

    def test_specific_time_filter(self) -> None:
        assert parse_search_query("time:2018-01-01") == [
            SearchFilter(
                key=SearchKey(name="time"),
                operator=">=",
                value=SearchValue(raw_value=datetime.datetime(2018, 1, 1, tzinfo=datetime.UTC)),
            ),
            SearchFilter(
                key=SearchKey(name="time"),
                operator="<",
                value=SearchValue(raw_value=datetime.datetime(2018, 1, 2, tzinfo=datetime.UTC)),
            ),
        ]

        assert parse_search_query("time:2018-01-01T05:06:07Z") == [
            SearchFilter(
                key=SearchKey(name="time"),
                operator=">=",
                value=SearchValue(
                    raw_value=datetime.datetime(2018, 1, 1, 5, 1, 7, tzinfo=datetime.UTC)
                ),
            ),
            SearchFilter(
                key=SearchKey(name="time"),
                operator="<",
                value=SearchValue(
                    raw_value=datetime.datetime(2018, 1, 1, 5, 12, 7, tzinfo=datetime.UTC)
                ),
            ),
        ]

        assert parse_search_query("time:2018-01-01T05:06:07+00:00") == [
            SearchFilter(
                key=SearchKey(name="time"),
                operator=">=",
                value=SearchValue(
                    raw_value=datetime.datetime(2018, 1, 1, 5, 1, 7, tzinfo=datetime.UTC)
                ),
            ),
            SearchFilter(
                key=SearchKey(name="time"),
                operator="<",
                value=SearchValue(
                    raw_value=datetime.datetime(2018, 1, 1, 5, 12, 7, tzinfo=datetime.UTC)
                ),
            ),
        ]

        assert parse_search_query("random:2018-01-01T05:06:07") == [
            SearchFilter(
                key=SearchKey(name="random"),
                operator="=",
                value=SearchValue(raw_value="2018-01-01T05:06:07"),
            )
        ]

    def test_invalid_time_format(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("time:0000-00-00")
        (msg,) = excinfo.value.args
        assert msg == "0000-00-00 is not a valid datetime query"

    def test_aggregate_time_filter(self) -> None:
        assert parse_search_query("last_seen():>2025-01-01") == [
            AggregateFilter(
                key=AggregateKey(name="last_seen()"),
                operator=">",
                value=SearchValue(
                    raw_value=datetime.datetime(2025, 1, 1, 0, 0, tzinfo=datetime.UTC)
                ),
            )
        ]
        assert parse_search_query("random():>2025-01-01") == [
            AggregateFilter(
                key=AggregateKey(name="random()"),
                operator="=",
                value=SearchValue(raw_value=">2025-01-01"),
            )
        ]

    def test_aggregate_time_filter_invalid_date_format(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("last_seen():>0000-00-00")
        (msg,) = excinfo.value.args
        assert msg == "0000-00-00 is not a valid ISO8601 date query"

    def test_timestamp_rollup(self) -> None:
        assert parse_search_query("timestamp.to_hour:2018-01-01T05:06:07+00:00") == [
            SearchFilter(
                key=SearchKey(name="timestamp.to_hour"),
                operator=">=",
                value=SearchValue(
                    raw_value=datetime.datetime(2018, 1, 1, 5, 1, 7, tzinfo=datetime.UTC)
                ),
            ),
            SearchFilter(
                key=SearchKey(name="timestamp.to_hour"),
                operator="<",
                value=SearchValue(
                    raw_value=datetime.datetime(2018, 1, 1, 5, 12, 7, tzinfo=datetime.UTC)
                ),
            ),
        ]

    def test_percentage_filter(self) -> None:
        assert parse_search_query("failure_rate():<5%") == [
            AggregateFilter(
                key=AggregateKey(name="failure_rate()"),
                operator="<",
                value=SearchValue(raw_value=0.05),
            )
        ]
        assert parse_search_query("last_seen():<5%") == [
            AggregateFilter(
                key=AggregateKey(name="last_seen()"),
                operator="=",
                value=SearchValue(raw_value="<5"),
            )
        ]

    def test_percentage_filter_unknown_column(self) -> None:
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("unknown():<5%")
        (msg,) = excinfo.value.args
        assert msg == "unknown is not a valid function"

    def test_binary_operators(self) -> None:
        ret_or = parse_search_query("has:release or has:something_else")
        assert ret_or == [
            SearchFilter(
                key=SearchKey(name="release"), operator="!=", value=SearchValue(raw_value="")
            ),
            "OR",
            SearchFilter(
                key=SearchKey(name="something_else"), operator="!=", value=SearchValue(raw_value="")
            ),
        ]

        ret_and = parse_search_query("has:release and has:something_else")
        assert ret_and == [
            SearchFilter(
                key=SearchKey(name="release"), operator="!=", value=SearchValue(raw_value="")
            ),
            "AND",
            SearchFilter(
                key=SearchKey(name="something_else"), operator="!=", value=SearchValue(raw_value="")
            ),
        ]

    def test_flags(self) -> None:
        ret_flags = parse_search_query("flags[feature.one]:true")
        assert ret_flags == [
            SearchFilter(
                key=SearchKey(name="flags[feature.one]"),
                operator="=",
                value=SearchValue(raw_value="true"),
            )
        ]

        ret_flags_numeric = parse_search_query("flags[feature.two,number]:123")
        assert ret_flags_numeric == [
            SearchFilter(
                key=SearchKey(name="flags[feature.two,number]"),
                operator="=",
                value=SearchValue(raw_value="123"),
            )
        ]

        ret_flags_string = parse_search_query("flags[feature.three,string]:prod")
        assert ret_flags_string == [
            SearchFilter(
                key=SearchKey(name="flags[feature.three,string]"),
                operator="=",
                value=SearchValue(raw_value="prod"),
            )
        ]

    def test_has_tag(self) -> None:
        # unquoted key
        assert parse_search_query("has:release") == [
            SearchFilter(
                key=SearchKey(name="release"), operator="!=", value=SearchValue(raw_value="")
            )
        ]

        # quoted key
        assert parse_search_query('has:"hi:there"') == [
            SearchFilter(
                key=SearchKey(name="hi:there"), operator="!=", value=SearchValue(raw_value="")
            )
        ]

        # malformed key
        with pytest.raises(InvalidSearchQuery):
            parse_search_query('has:"hi there"')

    def test_not_has_tag(self) -> None:
        # unquoted key
        assert parse_search_query("!has:release") == [
            SearchFilter(key=SearchKey(name="release"), operator="=", value=SearchValue(""))
        ]

        # quoted key
        assert parse_search_query('!has:"hi:there"') == [
            SearchFilter(key=SearchKey(name="hi:there"), operator="=", value=SearchValue(""))
        ]

    def test_allowed_keys(self) -> None:
        config = SearchConfig(allowed_keys={"good_key"})

        assert parse_search_query("good_key:123 bad_key:123 text") == [
            SearchFilter(key=SearchKey(name="good_key"), operator="=", value=SearchValue("123")),
            SearchFilter(key=SearchKey(name="bad_key"), operator="=", value=SearchValue("123")),
            SearchFilter(key=SearchKey(name="message"), operator="=", value=SearchValue("text")),
        ]

        with pytest.raises(InvalidSearchQuery, match="Invalid key for this search"):
            assert parse_search_query("good_key:123 bad_key:123 text", config=config)

        assert parse_search_query("good_key:123 text", config=config) == [
            SearchFilter(key=SearchKey(name="good_key"), operator="=", value=SearchValue("123")),
            SearchFilter(key=SearchKey(name="message"), operator="=", value=SearchValue("text")),
        ]

    def test_allowed_keys_apply_to_array_includes_keys(self) -> None:
        config = SearchConfig(allowed_keys={"good_key"})

        assert parse_search_query("good_key[*]:123", config=config) == [
            SearchFilter(key=SearchKey(name="good_key"), operator="=", value=SearchValue("123")),
        ]

        for query in ("bad_key[*]:123", '"bad_key"[*]:123', "bad_key[*]:12*"):
            with pytest.raises(InvalidSearchQuery, match="Invalid key for this search: bad_key"):
                parse_search_query(query, config=config)

    def test_blocked_keys_apply_to_array_includes_keys(self) -> None:
        config = SearchConfig(blocked_keys={"bad_key"})

        assert parse_search_query("some_key[*]:123", config=config) == [
            SearchFilter(key=SearchKey(name="some_key"), operator="=", value=SearchValue("123")),
        ]

        for query in ("bad_key[*]:123", '"bad_key"[*]:123', "!bad_key[*]:123"):
            with pytest.raises(InvalidSearchQuery, match="Invalid key for this search: bad_key"):
                parse_search_query(query, config=config)

    def test_blocked_keys(self) -> None:
        config = SearchConfig(blocked_keys={"bad_key"})

        assert parse_search_query("some_key:123 bad_key:123 text") == [
            SearchFilter(key=SearchKey(name="some_key"), operator="=", value=SearchValue("123")),
            SearchFilter(key=SearchKey(name="bad_key"), operator="=", value=SearchValue("123")),
            SearchFilter(key=SearchKey(name="message"), operator="=", value=SearchValue("text")),
        ]

        with pytest.raises(InvalidSearchQuery, match="Invalid key for this search: bad_key"):
            assert parse_search_query("some_key:123 bad_key:123 text", config=config)

        assert parse_search_query("some_key:123 some_other_key:456 text", config=config) == [
            SearchFilter(key=SearchKey(name="some_key"), operator="=", value=SearchValue("123")),
            SearchFilter(
                key=SearchKey(name="some_other_key"), operator="=", value=SearchValue("456")
            ),
            SearchFilter(key=SearchKey(name="message"), operator="=", value=SearchValue("text")),
        ]

    def test_invalid_aggregate_column_with_duration_filter(self) -> None:
        with self.assertRaisesMessage(
            InvalidSearchQuery,
            expected_message="avg: column argument invalid: stack.colno is not a numeric column",
        ):
            parse_search_query("avg(stack.colno):>500s")

    def test_invalid_numeric_aggregate_filter(self) -> None:
        with self.assertRaisesMessage(
            InvalidSearchQuery, "is not a valid number suffix, must be k, m or b"
        ):
            parse_search_query("min(measurements.size):3s")

        with self.assertRaisesMessage(
            InvalidSearchQuery, "is not a valid number suffix, must be k, m or b"
        ):
            parse_search_query("count_if(measurements.fcp, greater, 5s):3s")

    def test_is_query_unsupported(self) -> None:
        with pytest.raises(
            InvalidSearchQuery, match=".*queries are not supported in this search.*"
        ):
            parse_search_query("is:unassigned")

    def test_is_query_when_configured(self) -> None:
        config = SearchConfig.create_from(
            default_config,
            is_filter_translation={
                "assigned": ("status", ("unassigned", False)),
                "unassigned": ("status", ("unasssigned", True)),
            },
        )
        ret = parse_search_query("is:assigned", config=config)
        assert ret == [
            SearchFilter(
                key=SearchKey(name="status"),
                operator="=",
                value=SearchValue(raw_value=("unassigned", False)),  # type: ignore[arg-type]  # XXX: soon
            )
        ]

    def test_is_query_invalid_is_value_when_configured(self) -> None:
        config = SearchConfig.create_from(
            default_config,
            is_filter_translation={
                "assigned": ("status", ("unassigned", False)),
                "unassigned": ("status", ("unasssigned", True)),
            },
        )
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("is:unrelated", config=config)
        (msg,) = excinfo.value.args
        assert msg == "Invalid value for \"is\" search, valid values are ['assigned', 'unassigned']"

    def test_is_query_invalid_is_value_syntax(self) -> None:
        config = SearchConfig.create_from(
            default_config,
            is_filter_translation={
                "assigned": ("status", ("unassigned", False)),
                "unassigned": ("status", ("unasssigned", True)),
            },
        )
        with pytest.raises(InvalidSearchQuery) as excinfo:
            parse_search_query("is:[assigned]", config=config)
        (msg,) = excinfo.value.args
        assert msg == '"in" syntax invalid for "is" search'

    def test_escaping_asterisk(self) -> None:
        # the asterisk is escaped with a preceding backslash, so it's a literal and not a wildcard
        search_filters = parse_search_query(r"title:a\*b")
        assert search_filters == [
            SearchFilter(key=SearchKey(name="title"), operator="=", value=SearchValue(r"a\*b"))
        ]
        search_filter = search_filters[0]
        # the slash should be removed in the final value
        assert isinstance(search_filter, SearchFilter)
        assert search_filter.value.value == "a*b"

        # the first and last asterisks arent escaped with a preceding backslash, so they're
        # wildcards and not literals
        search_filters = parse_search_query(r"title:*\**")
        assert search_filters == [
            SearchFilter(key=SearchKey(name="title"), operator="=", value=SearchValue(r"*\**"))
        ]
        search_filter = search_filters[0]
        assert isinstance(search_filter, SearchFilter)
        assert search_filter.value.value == r"^.*\*.*$"

    @pytest.mark.xfail(reason="escaping backslashes is not supported yet")
    def test_escaping_backslashes(self) -> None:
        search_filters = parse_search_query(r"title:a\\b")
        assert search_filters == [
            SearchFilter(key=SearchKey(name="title"), operator="=", value=SearchValue(r"a\\b"))
        ]
        search_filter = search_filters[0]
        # the extra slash should be removed in the final value
        assert isinstance(search_filter, SearchFilter)
        assert search_filter.value.value == r"a\b"

    @pytest.mark.xfail(reason="escaping backslashes is not supported yet")
    def test_trailing_escaping_backslashes(self) -> None:
        search_filters = parse_search_query(r"title:a\\")
        assert search_filters == [
            SearchFilter(key=SearchKey(name="title"), operator="=", value=SearchValue(r"a\\"))
        ]
        search_filter = search_filters[0]
        # the extra slash should be removed in the final value
        assert isinstance(search_filter, SearchFilter)
        assert search_filter.value.value == "a\\"

    def test_escaping_quotes(self) -> None:
        search_filters = parse_search_query(r"title:a\"b")
        assert search_filters == [
            SearchFilter(key=SearchKey(name="title"), operator="=", value=SearchValue(r'a"b'))
        ]
        search_filter = search_filters[0]
        # the slash should be removed in the final value
        assert isinstance(search_filter, SearchFilter)
        assert search_filter.value.value == 'a"b'

    def test_unescaped_quote_after_escaped_quote_raises(self) -> None:
        with pytest.raises(InvalidSearchQuery, match="Invalid quote"):
            parse_search_query('title:a\\""\\')

    def test_has_in_filter(self) -> None:
        assert parse_search_query("release:['some_text', 'some_other_text']") == [
            SearchFilter(
                key=SearchKey(name="release"),
                operator="IN",
                value=SearchValue(
                    [
                        "'some_text'",
                        "'some_other_text'",
                    ]
                ),
            )
        ]

        # normal has filter
        assert parse_search_query('has:"hi:there"') == [
            SearchFilter(
                key=SearchKey(name="hi:there"), operator="!=", value=SearchValue(raw_value="")
            )
        ]

        # actual expression simplified
        assert parse_search_query("has:release OR has:zoo") == [
            SearchFilter(
                key=SearchKey(name="release"),
                operator="!=",
                value=SearchValue(raw_value="", use_raw_value=False),
            ),
            "OR",
            SearchFilter(
                key=SearchKey(name="zoo"),
                operator="!=",
                value=SearchValue(raw_value="", use_raw_value=False),
            ),
        ]

        # actual expression in parentheses
        assert parse_search_query("(has:release OR has:zoo)") == [
            ParenExpression(
                children=[
                    SearchFilter(
                        key=SearchKey(name="release"),
                        operator="!=",
                        value=SearchValue(raw_value="", use_raw_value=False),
                    ),
                    "OR",
                    SearchFilter(
                        key=SearchKey(name="zoo"),
                        operator="!=",
                        value=SearchValue(raw_value="", use_raw_value=False),
                    ),
                ]
            ),
        ]

        # same expression with has in filter:
        assert parse_search_query("has:[release,zoo]") == [
            ParenExpression(
                children=[
                    SearchFilter(
                        key=SearchKey(name="release"),
                        operator="!=",
                        value=SearchValue(raw_value="", use_raw_value=False),
                    ),
                    "OR",
                    SearchFilter(
                        key=SearchKey(name="zoo"),
                        operator="!=",
                        value=SearchValue(raw_value="", use_raw_value=False),
                    ),
                ]
            ),
        ]
        # malformed key
        with pytest.raises(InvalidSearchQuery):
            parse_search_query('has:"hi there"')

    def test_has_in_filter_with_boolean_disabled(self) -> None:
        config = SearchConfig.create_from(default_config, allow_boolean=False)

        assert parse_search_query("has:[release]", config=config) == [
            SearchFilter(
                key=SearchKey(name="release"),
                operator="!=",
                value=SearchValue(raw_value=""),
            )
        ]
        with pytest.raises(InvalidSearchQuery, match="Boolean statements"):
            parse_search_query("has:[release,zoo]", config=config)

    def test_not_has_team_key_transaction_allowed_when_disabled(self) -> None:
        config = SearchConfig.create_from(default_config, allow_not_has_filter=False)

        assert parse_search_query(f"!has:{TEAM_KEY_TRANSACTION_ALIAS}", config=config) == [
            SearchFilter(
                key=SearchKey(name=TEAM_KEY_TRANSACTION_ALIAS),
                operator="=",
                value=SearchValue(raw_value="", use_raw_value=False),
            )
        ]
        assert parse_search_query(f"!has:[{TEAM_KEY_TRANSACTION_ALIAS}]", config=config) == [
            ParenExpression(
                children=[
                    SearchFilter(
                        key=SearchKey(name=TEAM_KEY_TRANSACTION_ALIAS),
                        operator="=",
                        value=SearchValue(raw_value="", use_raw_value=False),
                    )
                ]
            )
        ]

    def test_not_has_raises_when_disabled(self) -> None:
        config = SearchConfig.create_from(default_config, allow_not_has_filter=False)

        with pytest.raises(IncompatibleMetricsQuery):
            parse_search_query("!has:release", config=config)

        with pytest.raises(IncompatibleMetricsQuery):
            parse_search_query("!has:[release]", config=config)


@pytest.mark.parametrize(
    "raw,result",
    [
        (r"", r""),
        (r"foo", r"foo"),
        (r"foo*bar", r"^foo.*bar$"),
        (r"foo\*bar", r"foo*bar"),
        (r"foo\\*bar", r"^foo\\.*bar$"),
        (r"foo\\\*bar", r"foo\\*bar"),
        (r"foo*", r"^foo.*$"),
        (r"foo\*", r"foo*"),
        (r"foo\\*", r"^foo\\.*$"),
        (r"foo\\\*", r"foo\\*"),
        (r"*bar", r"^.*bar$"),
        (r"\*bar", r"*bar"),
        (r"\\*bar", r"^\\.*bar$"),
        (r"\\\*bar", r"\\*bar"),
        (r"*\**", r"^.*\*.*$"),
        (r"\*a\*b\*c\*", r"*a*b*c*"),
        (r"\*\*\*aaa\*\*\*", r"***aaa***"),
    ],
)
def test_search_value(raw: str, result: str) -> None:
    search_value = SearchValue(raw)
    assert search_value.value == result


@pytest.mark.parametrize(
    "query",
    [
        "event.type:=transaction",
        "!event.type:[transaction]",
        "event.type:[transaction, event]",
        "event.type:[1, 2]",
        "transaction.duration:>=1.0",
        "transaction.duration:>1.0",
        "transaction.duration:=1.0",
        "transaction.duration:<=1.0",
        "transaction.duration:<1.0",
    ],
)
def test_search_filter_to_query_string(query: str) -> None:
    """
    Does a round trip (from query string to tokens and back to query string)
    """

    filters = parse_search_query(query)
    assert len(filters) == 1
    assert isinstance(filters[0], SearchFilter)
    actual = filters[0].to_query_string()
    assert actual == query


@pytest.mark.parametrize(
    "value,expected_query_string",
    [
        (1, "1"),
        ("abc", "abc"),
        ([1, 2, 3], "[1, 2, 3]"),
        (["a", "b", "c"], "[a, b, c]"),
        (datetime.datetime(2023, 10, 15, 11, 12, 13), "2023-10-15T11:12:13"),
    ],
)
def test_search_value_to_query_string(value: object, expected_query_string: str) -> None:
    """
    Test turning a QueryValue back to a string usable in a query string
    """

    search_value = SearchValue(
        cast("str | float | datetime.datetime | Sequence[float] | Sequence[str] | None", value)
    )
    actual = search_value.to_query_string()

    assert actual == expected_query_string


@pytest.mark.parametrize(
    ["value", "expected_kind", "expected_value"],
    [
        (1, "other", 1),
        ("1", "other", "1"),
        ("*", "suffix", ""),  # consider special casing this
        ("*foo", "suffix", "foo"),
        ("foo*", "prefix", "foo"),
        ("*foo*", "infix", "foo"),
        (r"\*foo", "other", r"*foo"),
        (r"\\*foo", "other", r"^\\.*foo$"),
        (r"foo\*", "other", r"foo*"),
        (r"foo\\*", "prefix", r"foo\\"),
        ("*f*o*o*", "other", "^.*f.*o.*o.*$"),
        (r"*foo\*", "suffix", r"foo*"),
        (r"*foo\\*", "infix", r"foo\\"),
        pytest.param("*Case*", "infix", "Case", id="infix casing is kept"),
        pytest.param("*Case", "suffix", "case", id="suffix is lower cased"),
        pytest.param("Case*", "prefix", "case", id="prefix is lower cased"),
    ],
)
def test_search_value_classify_and_format_wildcard(
    value: object, expected_kind: str, expected_value: object
) -> None:
    """
    Test classifying the wildcard type into one of prefix/suffix/infix/other
    and formatting the value according to the classification results.
    """
    search_value = SearchValue(
        cast("str | float | datetime.datetime | Sequence[float] | Sequence[str] | None", value)
    )
    kind, wildcard = search_value.classify_and_format_wildcard()
    assert (kind, wildcard) == (expected_kind, expected_value)


@pytest.mark.parametrize(
    ["pattern", "clickhouse"],
    [
        pytest.param("simple", "simple", id="simple"),
        pytest.param("wild * card", "wild % card", id="wildcard"),
        pytest.param("under_score", "under\\_score", id="underscore"),
        pytest.param("per%centage", "per\\%centage", id="percentage"),
        pytest.param("ast\\*erisk", "ast*erisk", id="asterisk"),
        pytest.param("c*o_m%p\\*lex", "c%o\\_m\\%p*lex", id="complex"),
    ],
)
def test_translate_wildcard_as_clickhouse_pattern(pattern: str, clickhouse: str) -> None:
    assert translate_wildcard_as_clickhouse_pattern(pattern) == clickhouse


@pytest.mark.parametrize(
    ["pattern"],
    [
        pytest.param("\\."),
        pytest.param("\\%"),
        pytest.param("\\_"),
    ],
)
def test_invalid_translate_wildcard_as_clickhouse_pattern(pattern: str) -> None:
    with pytest.raises(InvalidSearchQuery):
        assert translate_wildcard_as_clickhouse_pattern(pattern)


@pytest.mark.parametrize(
    ["query", "key", "value"],
    [
        pytest.param("tags[foo/bar]:baz", "message", "tags[foo/bar]:baz"),
        pytest.param("flags[foo/bar]:baz", "message", "flags[foo/bar]:baz"),
        pytest.param("tags[foo]:true", "tags[foo]", "true"),
        pytest.param("tags[foo,string]:true", "tags[foo,string]", "true"),
        pytest.param("tags[foo:bar,string]:true", "tags[foo:bar,string]", "true"),
        pytest.param("tags[foo,number]:0", "tags[foo,number]", "0"),
        pytest.param("tags[foo:bar,number]:0", "tags[foo:bar,number]", "0"),
        pytest.param("tags[foo,boolean]:true", "tags[foo,boolean]", "true"),
        pytest.param("tags[foo:bar,boolean]:true", "tags[foo:bar,boolean]", "true"),
        pytest.param("tags[foo,array]:bar", "tags[foo,array]", "bar"),
        pytest.param("tags[foo:bar,array]:baz", "tags[foo:bar,array]", "baz"),
        pytest.param("flags[foo]:true", "flags[foo]", "true"),
        pytest.param("flags[foo,string]:true", "flags[foo,string]", "true"),
        pytest.param("flags[foo:bar,string]:true", "flags[foo:bar,string]", "true"),
        pytest.param("flags[foo,number]:0", "flags[foo,number]", "0"),
        pytest.param("flags[foo:bar,number]:0", "flags[foo:bar,number]", "0"),
    ],
)
def test_handles_special_character_in_tags_and_flags(query: str, key: str, value: str) -> None:
    parsed = parse_search_query(query)
    assert parsed == [SearchFilter(SearchKey(key), "=", SearchValue(value))]


@pytest.mark.parametrize(
    ["query", "key"],
    [
        pytest.param("has:tags[foo]", "tags[foo]"),
        pytest.param("has:tags[foo,string]", "tags[foo,string]"),
        pytest.param("has:tags[foo,number]", "tags[foo,number]"),
        pytest.param("has:tags[foo,boolean]", "tags[foo,boolean]"),
        pytest.param("has:tags[foo:bar]", "tags[foo:bar]"),
        pytest.param("has:tags[foo:bar,string]", "tags[foo:bar,string]"),
        pytest.param("has:tags[foo:bar,number]", "tags[foo:bar,number]"),
        pytest.param("has:tags[foo:bar,boolean]", "tags[foo:bar,boolean]"),
        pytest.param("has:tags[foo,array]", "tags[foo,array]"),
        pytest.param("has:tags[foo:bar,array]", "tags[foo:bar,array]"),
        pytest.param("has:flags[foo]", "flags[foo]"),
        pytest.param("has:flags[foo,string]", "flags[foo,string]"),
        pytest.param("has:flags[foo,number]", "flags[foo,number]"),
        pytest.param("has:flags[foo:bar]", "flags[foo:bar]"),
        pytest.param("has:flags[foo:bar,string]", "flags[foo:bar,string]"),
        pytest.param("has:flags[foo:bar,number]", "flags[foo:bar,number]"),
    ],
)
def test_handles_has_tags_and_flags(query: str, key: str) -> None:
    parsed = parse_search_query(query)
    assert parsed == [SearchFilter(SearchKey(key), "!=", SearchValue(""))]


@pytest.mark.parametrize(
    ["value", "wildcard_op", "expected"],
    [
        # testing basic cases
        pytest.param("test", "", "test"),
        pytest.param("", WILDCARD_OPERATOR_MAP["contains"], ""),
        pytest.param("*test*", WILDCARD_OPERATOR_MAP["contains"], "*\\*test\\**"),
        pytest.param("\\*test\\*", WILDCARD_OPERATOR_MAP["contains"], "*\\*test\\**"),
    ],
)
def test_gen_wildcard_value(value: str, wildcard_op: str, expected: str) -> None:
    assert gen_wildcard_value(value, wildcard_op) == expected


@pytest.mark.parametrize(
    ["query", "expected"],
    [
        # --- contains ---
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}test", "span.op:=^.*test.*$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}*test", "span.op:=^.*\\*test.*$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}test*", "span.op:=^.*test\\*.*$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}*test*",
            "span.op:=^.*\\*test\\*.*$",
        ),
        # --- contains quoted text ---
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}"test 1"',
            "span.op:=^.*test\\ 1.*$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}"*test 1"',
            "span.op:=^.*\\*test\\ 1.*$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}"test 1*"',
            "span.op:=^.*test\\ 1\\*.*$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}"*test 1*"',
            "span.op:=^.*\\*test\\ 1\\*.*$",
        ),
        # --- contains text list ---
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}[test, test2]",
            "span.op:[*test*, *test2*]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}[*test, *test2]",
            "span.op:[*\\*test*, *\\*test2*]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}[test*, test2*]",
            "span.op:[*test\\**, *test2\\**]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}[*test*, *test2*]",
            "span.op:[*\\*test\\**, *\\*test2\\**]",
        ),
        # --- contains quoted text list ---
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}["test 1", "test 2"]',
            "span.op:[*test 1*, *test 2*]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}["*test 1", "*test 2"]',
            "span.op:[*\\*test 1*, *\\*test 2*]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}["test 1*", "test 2*"]',
            "span.op:[*test 1\\**, *test 2\\**]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}["*test 1*", "*test 2*"]',
            "span.op:[*\\*test 1\\**, *\\*test 2\\**]",
        ),
    ],
)
def test_handles_contains_wildcard_op_translations(query: str, expected: str) -> None:
    filters = parse_search_query(query)
    assert len(filters) == 1
    assert isinstance(filters[0], SearchFilter)
    actual = filters[0].to_query_string()
    assert actual == expected


@pytest.mark.parametrize(
    ["query", "expected"],
    [
        # --- StartsWith ---
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}test", "span.op:=^test.*$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}*test", "span.op:=^\\*test.*$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}test*", "span.op:=^test\\*.*$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}*test*",
            "span.op:=^\\*test\\*.*$",
        ),
        # --- StartsWith quoted text ---
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}"test 1"',
            "span.op:=^test\\ 1.*$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}"*test 1"',
            "span.op:=^\\*test\\ 1.*$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}"test 1*"',
            "span.op:=^test\\ 1\\*.*$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}"*test 1*"',
            "span.op:=^\\*test\\ 1\\*.*$",
        ),
        # --- StartsWith text list ---
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}[test, test2]",
            "span.op:[test*, test2*]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}[*test, *test2]",
            "span.op:[\\*test*, \\*test2*]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}[test*, test2*]",
            "span.op:[test\\**, test2\\**]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}[*test*, *test2*]",
            "span.op:[\\*test\\**, \\*test2\\**]",
        ),
        # --- StartsWith quoted text list ---
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}["test 1", "test 2"]',
            "span.op:[test 1*, test 2*]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}["*test 1", "*test 2"]',
            "span.op:[\\*test 1*, \\*test 2*]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}["test 1*", "test 2*"]',
            "span.op:[test 1\\**, test 2\\**]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}StartsWith{WILDCARD_UNICODE}["*test 1*", "*test 2*"]',
            "span.op:[\\*test 1\\**, \\*test 2\\**]",
        ),
    ],
)
def test_handles_starts_with_wildcard_op_translations(query: str, expected: str) -> None:
    filters = parse_search_query(query)
    assert len(filters) == 1
    assert isinstance(filters[0], SearchFilter)
    actual = filters[0].to_query_string()
    assert actual == expected


regex_config = SearchConfig.create_from(default_config, allow_regex=True)


@pytest.mark.parametrize(
    ["query", "expected_operator", "expected_value"],
    [
        pytest.param("span.op://^test$//", "=", "^test$", id="anchored"),
        pytest.param("span.op://api///", "=", "api/", id="trailing slash in the pattern"),
        pytest.param("span.op://5//", "=", "5", id="numeric-looking pattern"),
        pytest.param("span.op://>5//", "=", ">5", id="operator-looking pattern"),
        pytest.param("!span.op://^test$//", "!=", "^test$", id="negated"),
        pytest.param("span.op://a*b//", "=", "a*b", id="quantifier"),
        pytest.param("span.op://a\\*b//", "=", "a\\*b", id="escaped asterisk"),
        pytest.param("span.op://\\pL+//", "=", "\\pL+", id="unicode class"),
        pytest.param("span.op://a b|c//", "=", "a b|c", id="unquoted spaces"),
        pytest.param("span.op://[0-9]//", "=", "[0-9]", id="lone character class"),
    ],
)
def test_parses_regex_op_without_rewriting_the_pattern(
    query: str, expected_operator: str, expected_value: str
) -> None:
    filters = parse_search_query(query, config=regex_config)
    assert len(filters) == 1
    assert isinstance(filters[0], SearchFilter)
    assert filters[0].operator == expected_operator
    assert filters[0].value.is_regex is True
    assert filters[0].value.is_wildcard() is False
    assert filters[0].value.value == expected_value


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("!span.op://^test$//", id="negated"),
        pytest.param("span.op://^(foo|bar) baz$//", id="parens and spaces"),
        pytest.param('span.op://"quoted"//', id="embedded quotes"),
        pytest.param(r"span.op://https?://example\.com///", id="embedded and trailing slashes"),
    ],
)
def test_round_trips_a_regex_op_through_to_query_string(query: str) -> None:
    filters = parse_search_query(query, config=regex_config)
    assert len(filters) == 1
    assert isinstance(filters[0], SearchFilter)
    assert parse_search_query(filters[0].to_query_string(), config=regex_config) == filters


@pytest.mark.parametrize(
    ["query", "expected_message"],
    [
        pytest.param(
            "span.op://[a-//",
            "span.op: Invalid regex (RE2 syntax): missing ]: [a-",
            id="unterminated character set",
        ),
        pytest.param(
            "span.op://foo(?=bar)//",
            "span.op: Invalid regex (RE2 syntax): invalid perl operator: (?=",
            id="lookahead",
        ),
    ],
)
def test_rejects_an_invalid_regex_pattern(query: str, expected_message: str) -> None:
    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query(query, config=regex_config)
    assert str(err.value) == expected_message


@pytest.mark.parametrize(
    "pattern",
    [
        pytest.param(r"\p{L}{100}", id="repeated unicode class"),
        pytest.param(
            r"(?s)(?:\p{L}|\p{N}|\p{P}){350}Z", id="repeated alternation of unicode classes"
        ),
        pytest.param(
            "(?:[ᏺ-\U0001041b][ᏺ-\U0001041b][ȧ-Կ][ȧ-Կ][ȧ-Կ][ȧ-Կ][ȧ-Կ][ȧ-Կ][\x80-Կ]){1000}",
            id="case folding grows the program",
        ),
        pytest.param(
            "[" + "".join(chr(c) for c in range(0x100, 0x170, 2)) + "]{1000}",
            id="case folding shrinks the program",
        ),
    ],
)
def test_rejects_a_regex_pattern_when_it_compiles_too_large(pattern: str) -> None:
    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query(f"message://{pattern}//", config=regex_config)

    assert str(err.value) == (
        "message: Regex is too complex. Try fewer repetitions or narrower character classes."
    )


def test_parses_regex_filters_when_a_query_has_the_maximum_count() -> None:
    query = " ".join(f"message://^{i}//" for i in range(MAX_REGEX_FILTERS_PER_QUERY))

    filters = parse_search_query(query, config=regex_config)

    assert len(filters) == MAX_REGEX_FILTERS_PER_QUERY


def test_rejects_regex_filters_when_a_query_has_more_than_the_maximum_count() -> None:
    query = " OR ".join(f"message://^{i}//" for i in range(MAX_REGEX_FILTERS_PER_QUERY + 1))

    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query(query, config=regex_config)

    assert str(err.value) == f"Queries are limited to {MAX_REGEX_FILTERS_PER_QUERY} regex filters."


def test_parses_a_regex_value_on_an_array_includes_key_as_its_array_attribute() -> None:
    filters = parse_search_query("tags[foo[*],array]://^a//", config=regex_config)

    assert filters == [
        SearchFilter(
            key=SearchKey(name="tags[foo,array]"),
            operator="=",
            value=SearchValue("^a", use_raw_value=True, is_regex=True),
        )
    ]


def test_parses_a_regex_value_on_an_explicit_array_tag_key_as_its_array_attribute() -> None:
    filters = parse_search_query("tags[foo,array]://^a//", config=regex_config)

    assert filters == [
        SearchFilter(
            key=SearchKey(name="tags[foo,array]"),
            operator="=",
            value=SearchValue("^a", use_raw_value=True, is_regex=True),
        )
    ]


def test_parses_a_regex_value_alongside_aggregate_and_plain_filters() -> None:
    filters = parse_search_query("count():>5 message://^ERROR// env:prod", config=regex_config)

    assert filters == [
        AggregateFilter(key=AggregateKey(name="count()"), operator=">", value=SearchValue(5.0)),
        SearchFilter(
            key=SearchKey(name="message"),
            operator="=",
            value=SearchValue("^ERROR", use_raw_value=True, is_regex=True),
        ),
        SearchFilter(key=SearchKey(name="env"), operator="=", value=SearchValue("prod")),
    ]


def test_parses_a_regex_value_as_a_literal_when_the_config_does_not_allow_regex() -> None:
    filters = parse_search_query("transaction://api/users//")

    assert filters == [
        SearchFilter(
            key=SearchKey(name="transaction"), operator="=", value=SearchValue("//api/users//")
        )
    ]


def test_parses_an_empty_regex_pattern_as_a_literal() -> None:
    filters = parse_search_query("message:////", config=regex_config)

    assert filters == [
        SearchFilter(key=SearchKey(name="message"), operator="=", value=SearchValue("////"))
    ]


def test_parses_a_quoted_regex_value_as_a_literal() -> None:
    filters = parse_search_query('message:"//api/users//"', config=regex_config)

    assert filters == [
        SearchFilter(
            key=SearchKey(name="message"), operator="=", value=SearchValue("//api/users//")
        )
    ]


def test_ends_a_regex_value_at_the_first_delimiter_followed_by_a_space() -> None:
    filters = parse_search_query("message://a// b//", config=regex_config)

    assert filters == [
        SearchFilter(
            key=SearchKey(name="message"),
            operator="=",
            value=SearchValue("a", use_raw_value=True, is_regex=True),
        ),
        SearchFilter(key=SearchKey(name="message"), operator="=", value=SearchValue("b//")),
    ]


def test_parses_a_regex_pattern_at_the_length_limit() -> None:
    pattern = "a" * MAX_REGEX_PATTERN_LENGTH

    filters = parse_search_query(f"message://{pattern}//", config=regex_config)

    assert filters == [
        SearchFilter(
            key=SearchKey(name="message"),
            operator="=",
            value=SearchValue(pattern, use_raw_value=True, is_regex=True),
        )
    ]


def test_parses_a_regex_pattern_under_the_limit_when_escapes_count_as_one() -> None:
    pattern = r"^(https?:\/\/)?(www\.)?([a-zA-Z0-9-]+)(\.[a-zA-Z]{2,})(\/[^\s]*)?$"

    filters = parse_search_query(f"message://{pattern}//", config=regex_config)

    assert filters == [
        SearchFilter(
            key=SearchKey(name="message"),
            operator="=",
            value=SearchValue(pattern, use_raw_value=True, is_regex=True),
        )
    ]


def test_rejects_a_regex_pattern_over_the_limit_when_escapes_count_as_one() -> None:
    pattern = r"\." * (MAX_REGEX_PATTERN_LENGTH + 1)

    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query(f"message://{pattern}//", config=regex_config)

    assert str(err.value).startswith("message: Regex patterns are limited to")


@pytest.mark.parametrize(
    ["query", "key", "length"],
    [
        pytest.param("message://{pattern}//", "message", MAX_REGEX_PATTERN_LENGTH + 1, id="plain"),
        pytest.param(
            "!message://{pattern}// env:prod",
            "message",
            MAX_REGEX_PATTERN_LENGTH + 1,
            id="negated then another filter",
        ),
        pytest.param(
            "tags[foo[*],array]://{pattern}//",
            "tags[foo,array]",
            MAX_REGEX_PATTERN_LENGTH + 1,
            id="array key",
        ),
        pytest.param(
            "url://a.com/ OR url://{pattern}//",
            "url",
            MAX_REGEX_PATTERN_LENGTH + 1,
            id="unquoted literal before a pattern",
        ),
        pytest.param("message://{pattern}//", "message", 2000, id="too long to scan"),
        pytest.param(
            "message://{pattern} {pattern}//", "message", 2000, id="too long to scan with spaces"
        ),
        pytest.param(
            "tags[foo[*],array]://{pattern}//",
            "tags[foo,array]",
            2000,
            id="too long to scan on an array key",
        ),
    ],
)
def test_rejects_a_regex_pattern_over_the_length_limit(query: str, key: str, length: int) -> None:
    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query(query.format(pattern="a" * length), config=regex_config)

    assert str(err.value) == (
        f"{key}: Regex patterns are limited to {MAX_REGEX_PATTERN_LENGTH} characters. "
        'To search for a literal value that starts with //, quote it: "//..."'
    )


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("url://{value}", id="unclosed"),
        pytest.param("url:=//{value}//", id="explicit operator"),
        pytest.param('url:"//{value}//"', id="quoted"),
    ],
)
def test_parses_a_long_literal_that_starts_with_the_regex_delimiter(query: str) -> None:
    value = "a" * (MAX_REGEX_PATTERN_LENGTH + 1)

    filters = parse_search_query(query.format(value=value), config=regex_config)

    assert [(f.key.name, f.value.is_regex) for f in filters if isinstance(f, SearchFilter)] == [
        ("url", False)
    ]


cross_attribute_config = SearchConfig.create_from(default_config, allow_cross_attribute=True)


@pytest.mark.parametrize(
    ["query", "expected_operator", "expected_value"],
    [
        pytest.param("*:foo", "=", "foo", id="plain"),
        pytest.param("!*:foo", "!=", "foo", id="negated"),
        pytest.param("*:=foo", "=", "=foo", id="equals sign"),
        pytest.param("*:!=foo", "=", "!=foo", id="not equals sign"),
        pytest.param("*:>5", "=", ">5", id="greater than sign"),
        pytest.param("*:<=foo", "=", "<=foo", id="less than or equal sign"),
        pytest.param("*:>=5ms", "=", ">=5ms", id="greater than or equal sign"),
        pytest.param("*:<2024-01-01", "=", "<2024-01-01", id="less than sign"),
        pytest.param("*:>", "=", ">", id="lone operator sign"),
        pytest.param("!*:>5", "!=", ">5", id="negated operator sign"),
        pytest.param("*:*foo*", "=", "*foo*", id="wildcards"),
        pytest.param('*:"foo bar"', "=", "foo bar", id="quoted"),
        pytest.param('*:">5"', "=", ">5", id="quoted operator-looking value"),
        pytest.param(
            f"*:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}foo", "=", "*foo*", id="contains"
        ),
        pytest.param(
            f"*:{WILDCARD_UNICODE}Contains{WILDCARD_UNICODE}>5",
            "=",
            "*>5*",
            id="contains an operator sign",
        ),
        pytest.param("*:[foo, bar]", "IN", ["foo", "bar"], id="list"),
        pytest.param("!*:[foo, *bar*]", "NOT IN", ["foo", "*bar*"], id="negated list"),
        pytest.param("*:5", "=", "5", id="numeric-looking value"),
        pytest.param("*:5ms", "=", "5ms", id="duration-looking value"),
        pytest.param("*:true", "=", "true", id="boolean-looking value"),
        pytest.param("*:2024-01-01", "=", "2024-01-01", id="date-looking value"),
    ],
)
def test_parses_a_cross_attribute_filter_when_the_config_allows_it(
    query: str, expected_operator: str, expected_value: str | list[str]
) -> None:
    filters = parse_search_query(query, config=cross_attribute_config)

    assert filters == [
        SearchFilter(SearchKey(CROSS_ATTRIBUTE_KEY), expected_operator, SearchValue(expected_value))
    ]


@pytest.mark.parametrize(
    ["query", "expected_operator"],
    [
        pytest.param("*://^foo$//", "=", id="plain"),
        pytest.param("!*://^foo$//", "!=", id="negated"),
    ],
)
def test_parses_a_cross_attribute_regex_filter_when_the_config_allows_both(
    query: str, expected_operator: str
) -> None:
    config = SearchConfig.create_from(cross_attribute_config, allow_regex=True)

    filters = parse_search_query(query, config=config)

    assert filters == [
        SearchFilter(
            SearchKey(CROSS_ATTRIBUTE_KEY),
            expected_operator,
            SearchValue("^foo$", use_raw_value=True, is_regex=True),
        )
    ]


def test_rejects_a_cross_attribute_regex_pattern_too_long_to_scan() -> None:
    config = SearchConfig.create_from(cross_attribute_config, allow_regex=True)

    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query(f"*://{'a' * 2000}//", config=config)

    assert str(err.value) == (
        f"*: Regex patterns are limited to {MAX_REGEX_PATTERN_LENGTH} characters. "
        'To search for a literal value that starts with //, quote it: "//..."'
    )


def test_parses_a_cross_attribute_regex_value_as_a_literal_when_regex_is_off() -> None:
    filters = parse_search_query("*://^foo$//", config=cross_attribute_config)

    assert filters == [SearchFilter(SearchKey(CROSS_ATTRIBUTE_KEY), "=", SearchValue("//^foo$//"))]


def test_parses_a_cross_attribute_filter_alongside_other_filters_and_free_text() -> None:
    filters = parse_search_query(
        "error (*:foo OR level:warn) !*:[a, b] timeout", config=cross_attribute_config
    )

    assert filters == [
        SearchFilter(SearchKey("message"), "=", SearchValue("error")),
        ParenExpression(
            [
                SearchFilter(SearchKey(CROSS_ATTRIBUTE_KEY), "=", SearchValue("foo")),
                "OR",
                SearchFilter(SearchKey("level"), "=", SearchValue("warn")),
            ]
        ),
        SearchFilter(SearchKey(CROSS_ATTRIBUTE_KEY), "NOT IN", SearchValue(["a", "b"])),
        SearchFilter(SearchKey("message"), "=", SearchValue("timeout")),
    ]


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("*:foo", id="plain"),
        pytest.param("!*:foo", id="negated"),
        pytest.param("*:>5", id="operator sign"),
        pytest.param("*:[foo, bar]", id="list"),
        pytest.param("*://^foo$//", id="regex"),
        pytest.param("error *:foo timeout", id="between free text"),
    ],
)
def test_parses_a_cross_attribute_filter_as_free_text_when_the_config_does_not_allow_it(
    query: str,
) -> None:
    config = SearchConfig.create_from(default_config, allow_regex=True)

    filters = parse_search_query(query, config=config)

    assert filters == [SearchFilter(SearchKey("message"), "=", SearchValue(query))]


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("*foo:bar", id="key starting with an asterisk"),
        pytest.param("**:bar", id="double asterisk key"),
        pytest.param("*[*]:bar", id="array includes"),
        pytest.param("*():>5", id="aggregate"),
    ],
)
def test_parses_other_asterisk_keys_as_free_text_when_the_config_allows_cross_attribute(
    query: str,
) -> None:
    filters = parse_search_query(query, config=cross_attribute_config)

    assert filters == [SearchFilter(SearchKey("message"), "=", SearchValue(query))]


@pytest.mark.parametrize(
    ["query", "expected_message"],
    [
        pytest.param("*:", "Empty string after '*:'", id="empty value"),
        pytest.param(
            "has:*",
            'Invalid format for "has" search: was expecting a field or tag instead',
            id="has",
        ),
    ],
)
def test_rejects_an_unsupported_cross_attribute_form_when_the_config_allows_it(
    query: str, expected_message: str
) -> None:
    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query(query, config=cross_attribute_config)

    assert str(err.value) == expected_message


def test_rejects_a_cross_attribute_filter_when_the_key_is_blocked() -> None:
    config = SearchConfig.create_from(cross_attribute_config, blocked_keys={CROSS_ATTRIBUTE_KEY})

    with pytest.raises(InvalidSearchQuery) as err:
        parse_search_query("*:foo", config=config)

    assert str(err.value) == "Invalid key for this search: *"


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("*:foo", id="plain"),
        pytest.param("!*:foo", id="negated"),
        pytest.param("*:>5", id="operator sign"),
        pytest.param("!*:!=foo", id="negated not equals sign"),
        pytest.param("!*:[foo, bar]", id="negated list"),
        pytest.param("*://^foo$//", id="regex"),
    ],
)
def test_round_trips_a_cross_attribute_filter_through_to_query_string(query: str) -> None:
    config = SearchConfig.create_from(cross_attribute_config, allow_regex=True)
    filters = parse_search_query(query, config=config)
    assert len(filters) == 1
    assert isinstance(filters[0], SearchFilter)

    round_tripped = parse_search_query(filters[0].to_query_string(), config=config)

    assert round_tripped == filters


@pytest.mark.parametrize(
    ["query", "expected"],
    [
        # --- EndsWith ---
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}test", "span.op:=^.*test$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}*test", "span.op:=^.*\\*test$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}test*", "span.op:=^.*test\\*$"
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}*test*",
            "span.op:=^.*\\*test\\*$",
        ),
        # --- EndsWith quoted text ---
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}"test 1"',
            "span.op:=^.*test\\ 1$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}"*test 1"',
            "span.op:=^.*\\*test\\ 1$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}"test 1*"',
            "span.op:=^.*test\\ 1\\*$",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}"*test 1*"',
            "span.op:=^.*\\*test\\ 1\\*$",
        ),
        # --- EndsWith text list ---
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}[test, test2]",
            "span.op:[*test, *test2]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}[*test, *test2]",
            "span.op:[*\\*test, *\\*test2]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}[test*, test2*]",
            "span.op:[*test\\*, *test2\\*]",
        ),
        pytest.param(
            f"span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}[*test*, *test2*]",
            "span.op:[*\\*test\\*, *\\*test2\\*]",
        ),
        # --- EndsWith quoted text list ---
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}["test 1", "test 2"]',
            "span.op:[*test 1, *test 2]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}["*test 1", "*test 2"]',
            "span.op:[*\\*test 1, *\\*test 2]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}["test 1*", "test 2*"]',
            "span.op:[*test 1\\*, *test 2\\*]",
        ),
        pytest.param(
            f'span.op:{WILDCARD_UNICODE}EndsWith{WILDCARD_UNICODE}["*test 1*", "*test 2*"]',
            "span.op:[*\\*test 1\\*, *\\*test 2\\*]",
        ),
    ],
)
def test_handles_ends_with_wildcard_op_translations(query: str, expected: str) -> None:
    filters = parse_search_query(query)
    assert len(filters) == 1
    assert isinstance(filters[0], SearchFilter)
    actual = filters[0].to_query_string()
    assert actual == expected


@pytest.mark.parametrize(
    "query,expected",
    [
        pytest.param(
            "frame_filenames[*]:foo",
            [
                SearchFilter(
                    key=SearchKey(name="frame_filenames"),
                    operator="=",
                    value=SearchValue("foo"),
                )
            ],
            id="bare_first_class_key",
        ),
        pytest.param(
            '"frame_filenames"[*]:foo',
            [
                SearchFilter(
                    key=SearchKey(name="frame_filenames"),
                    operator="=",
                    value=SearchValue("foo"),
                )
            ],
            id="quoted_first_class_key_normalizes",
        ),
        pytest.param(
            "tags[my_tag[*], array]:foo",
            [
                SearchFilter(
                    key=SearchKey(name="tags[my_tag,array]"),
                    operator="=",
                    value=SearchValue("foo"),
                )
            ],
            id="tag_form",
        ),
        pytest.param(
            "!frame_filenames[*]:foo",
            [
                SearchFilter(
                    key=SearchKey(name="frame_filenames"),
                    operator="!=",
                    value=SearchValue("foo"),
                )
            ],
            id="negation_inverts_to_not_equals",
        ),
        pytest.param(
            'frame_filenames[*]:"foo bar"',
            [
                SearchFilter(
                    key=SearchKey(name="frame_filenames"),
                    operator="=",
                    value=SearchValue("foo bar"),
                )
            ],
            id="quoted_value_with_spaces",
        ),
        pytest.param(
            "frame_filenames[*]:foo level:error",
            [
                SearchFilter(
                    key=SearchKey(name="frame_filenames"),
                    operator="=",
                    value=SearchValue("foo"),
                ),
                SearchFilter(
                    key=SearchKey(name="level"),
                    operator="=",
                    value=SearchValue("error"),
                ),
            ],
            id="composes_with_other_filters",
        ),
    ],
)
def test_array_includes_filter(query: str, expected: list[SearchFilter]) -> None:
    assert parse_search_query(query) == expected


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("frame_filenames[*]:", id="rejects_empty_value"),
    ],
)
def test_array_includes_filter_rejects_invalid_input(query: str) -> None:
    with pytest.raises(InvalidSearchQuery):
        parse_search_query(query)


@pytest.mark.parametrize(
    "query,expected",
    [
        pytest.param(
            "stack.colno[*]:>5",
            [
                SearchFilter(
                    key=SearchKey(name="stack.colno"),
                    operator=">",
                    value=SearchValue("5"),
                )
            ],
            id="greater_than",
        ),
        pytest.param(
            "stack.colno[*]:<=0",
            [
                SearchFilter(
                    key=SearchKey(name="stack.colno"),
                    operator="<=",
                    value=SearchValue("0"),
                )
            ],
            id="less_than_or_equal",
        ),
    ],
)
def test_array_includes_filter_passes_through_comparison_operators(
    query: str, expected: list[SearchFilter]
) -> None:
    assert parse_search_query(query) == expected


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("timestamp:>yesterday", id="invalid date"),
        pytest.param("transaction.duration:>abc", id="invalid number"),
        pytest.param("user.email:", id="empty value"),
        pytest.param("is:foo", id="unsupported is"),
    ],
)
def test_rejects_an_invalid_query_as_a_search_query_parse_error(query: str) -> None:
    with pytest.raises(SearchQueryParseError):
        parse_search_query(query)


def test_rejects_an_incomplete_parse_as_a_search_query_parse_error() -> None:
    with pytest.raises(SearchQueryParseError) as err:
        parse_search_query("user.email:foo)")

    assert err.value.extra == {"idx": 15}


def test_keeps_an_invalid_function_argument_raised_while_parsing() -> None:
    error = InvalidFunctionArgumentQuery(
        "foo is invalid for parameter 1 in p75.", function="p75", argument="foo"
    )
    with patch("sentry.api.event_search.SearchVisitor.visit", side_effect=error):
        with pytest.raises(InvalidFunctionArgumentQuery) as err:
            parse_search_query("p75(foo):>1")

    assert err.value is error
