from unittest import mock

import pytest
from sentry_protos.snuba.v1.endpoint_trace_item_attributes_pb2 import (
    TraceItemAttributeNamesRequest,
    TraceItemAttributeNamesResponse,
)
from sentry_protos.snuba.v1.request_common_pb2 import RequestMeta
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey

from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap import utils
from sentry.search.eap.constants import SearchType
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.eap.utils import (
    attribute_name_exists,
    check_attribute_names_exist,
    get_stats_chunk_count,
    resolve_and_parse_formula,
    serialize_search_type,
)
from sentry.search.events.types import SnubaParams
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.cases import TestCase


@pytest.mark.parametrize(
    ("search_type", "expected"),
    [
        ("string", "string"),
        ("boolean", "boolean"),
        ("array", "array"),
        ("integer", "number"),
        ("duration", "number"),
    ],
)
def test_serialize_search_type_maps_to_the_public_type_name(
    search_type: SearchType, expected: str
) -> None:
    assert serialize_search_type(search_type) == expected


@pytest.mark.parametrize(
    ("attribute_count", "min_chunks", "expected"),
    [
        (0, 2, 2),
        (140, 1, 1),
        (141, 1, 2),
        (1120, 2, 8),
        (1121, 2, 9),
        (3360, 2, 24),
        (3361, 2, 25),
        (2800, 4, 20),
    ],
)
def test_get_stats_chunk_count(attribute_count: int, min_chunks: int, expected: int) -> None:
    assert get_stats_chunk_count(attribute_count, min_chunks) == expected


@pytest.mark.parametrize(
    ("attribute_count", "max_buckets", "expected"),
    [
        (0, 75, 2),
        (220, 75, 2),
        (266, 75, 2),
        (267, 75, 3),
        (3000, 75, 23),
        # 10_000 // 50 is above MAX_STATS_REQUEST_ATTRIBUTES, so that limit still applies
        (281, 50, 3),
        # Snuba treats zero as 10 buckets, and MAX_STATS_REQUEST_ATTRIBUTES still applies
        (281, 0, 3),
    ],
)
def test_get_stats_chunk_count_caps_response_rows(
    attribute_count: int, max_buckets: int, expected: int
) -> None:
    assert get_stats_chunk_count(attribute_count, 2, max_buckets=max_buckets) == expected


def test_attribute_name_exists_gives_up_past_the_page_bound() -> None:
    page_limit = 5
    # Every decoy contains the target name, so the substring match cannot narrow them away,
    # and the target sorts last: it only appears on the fourth page, past the bound.
    names = sorted({f"a_{index:03}_my_tag" for index in range(19)} | {"my_tag"})
    offsets = []

    def attribute_names_rpc(
        request: TraceItemAttributeNamesRequest,
    ) -> TraceItemAttributeNamesResponse:
        offsets.append(request.page_token.offset)
        page = names[request.page_token.offset :][: request.limit]
        return TraceItemAttributeNamesResponse(
            attributes=[
                TraceItemAttributeNamesResponse.Attribute(name=name, type=request.type)
                for name in page
            ]
        )

    with (
        mock.patch.object(utils, "ATTRIBUTE_NAME_LIMIT", page_limit),
        mock.patch("sentry.search.eap.utils.snuba_rpc.attribute_names_rpc", attribute_names_rpc),
    ):
        found = attribute_name_exists(RequestMeta(), AttributeKey.TYPE_STRING, "my_tag")

    assert not found
    assert offsets == [0, page_limit, page_limit * 2]


def test_attribute_name_exists_escapes_like_wildcards() -> None:
    requests = []

    def attribute_names_rpc(
        request: TraceItemAttributeNamesRequest,
    ) -> TraceItemAttributeNamesResponse:
        requests.append(request)
        return TraceItemAttributeNamesResponse(
            attributes=[
                TraceItemAttributeNamesResponse.Attribute(name="my_tag%", type=request.type)
            ]
        )

    with mock.patch("sentry.search.eap.utils.snuba_rpc.attribute_names_rpc", attribute_names_rpc):
        found = attribute_name_exists(RequestMeta(), AttributeKey.TYPE_STRING, "my_tag%")

    assert found
    # Snuba wraps the match in a LIKE pattern, so `_` and `%` must not act as wildcards.
    assert [request.value_substring_match for request in requests] == ["my\\_tag\\%"]


def test_check_attribute_names_exist_gives_up_past_the_page_bound() -> None:
    page_limit = 5
    # Every page comes back full of names nobody asked about, so paging never narrows
    # and never runs out: only the page bound stops it.
    decoys = [f"a_{index:03}" for index in range(100)]
    offsets = []

    def attribute_names_rpc(
        request: TraceItemAttributeNamesRequest,
    ) -> TraceItemAttributeNamesResponse:
        offsets.append(request.page_token.offset)
        page = decoys[request.page_token.offset :][: request.limit]
        return TraceItemAttributeNamesResponse(
            attributes=[
                TraceItemAttributeNamesResponse.Attribute(name=name, type=request.type)
                for name in page
            ]
        )

    with (
        mock.patch.object(utils, "ATTRIBUTE_NAME_LIMIT", page_limit),
        mock.patch("sentry.search.eap.utils.snuba_rpc.attribute_names_rpc", attribute_names_rpc),
    ):
        found = check_attribute_names_exist(RequestMeta(), {AttributeKey.TYPE_STRING: ["my_tag"]})

    assert found == set()
    assert offsets == [0, page_limit, page_limit * 2]


class TestParseFormula(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.org)
        self.formula = self.create_explore_saved_formula(organization=self.org)
        self.resolver = Spans.get_resolver(SnubaParams(), SearchResolverConfig())

    def test_parse_formula_wrong_args(self) -> None:
        with pytest.raises(
            InvalidSearchQuery, match=f"{self.formula.name} expected 2 arguments got 5"
        ):
            resolve_and_parse_formula(
                self.formula, ["300", "300", "300", "300", "300"], self.resolver
            )

    def test_parse_formula_wrong_arg_type(self) -> None:
        with pytest.raises(
            InvalidSearchQuery, match="threshold expected a number but got 'hello_world' instead"
        ):
            resolve_and_parse_formula(self.formula, ["span.duration", "hello_world"], self.resolver)

    def test_parse_formula_values_too_big(self) -> None:
        with pytest.raises(InvalidSearchQuery, match="which is outside the supported number range"):
            resolve_and_parse_formula(self.formula, ["span.duration", "inf"], self.resolver)
        with pytest.raises(InvalidSearchQuery, match="which is outside the supported number range"):
            resolve_and_parse_formula(
                self.formula, ["span.duration", "100000000000000000000"], self.resolver
            )
        with pytest.raises(InvalidSearchQuery, match="which is outside the supported number range"):
            resolve_and_parse_formula(
                self.formula, ["span.duration", "0.000000000000000000001"], self.resolver
            )

    def test_parse_formula_simple(self) -> None:
        equation = resolve_and_parse_formula(self.formula, ["span.duration", "300"], self.resolver)
        assert (
            equation
            == "(count_if(`span.duration:<300.0`) + count_if(`span.duration:>=300.0 and span.duration:<=1200.0`) / 2) / count()"
        )

        equation = resolve_and_parse_formula(
            self.formula, ["measurements.lcp", "400"], self.resolver
        )
        assert (
            equation
            == "(count_if(`measurements.lcp:<400.0`) + count_if(`measurements.lcp:>=400.0 and measurements.lcp:<=1600.0`) / 2) / count()"
        )
