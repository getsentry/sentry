from __future__ import annotations

from collections.abc import Generator
from typing import Any, NamedTuple, cast
from unittest.mock import MagicMock, patch

import pytest

from sentry.issue_detection.detectors.utils import (
    get_numeric_value_from_span,
    get_url_from_span,
    is_redis_span,
    parameterize_url_with_result,
    safer_urlparse,
    span_has_obfuscated_hostname,
)
from sentry.issue_detection.types import Span
from sentry.testutils.issue_detection.event_generators import create_span


@pytest.fixture
def mock_log_invalid_data() -> Generator[MagicMock]:
    with patch(
        "sentry.issue_detection.detectors.utils.log_invalid_span_data"
    ) as mock_log_invalid_data:
        yield mock_log_invalid_data


class URLTestCase(NamedTuple):
    url: str
    # Whether the URL's hostname has been scrubbed and/or parameterized
    is_obfuscated: bool
    # The netloc `safer_urlparse` should return
    netloc: str
    # The (url, path_params, query_params) `parameterize_url_with_result` should return
    parameterization: tuple[str, list[str], dict[str, list[str]]]


class TestDetectorUtils:
    test_cases = [
        URLTestCase(
            "https://[Filtered]/dogs/1121",
            True,
            "[Filtered]",
            ("https://[Filtered]/dogs/*", ["1121"], {}),
        ),
        URLTestCase(
            "https://[Filtered]/dogs/[Filtered]/1121",
            True,
            "[Filtered]",
            ("https://[Filtered]/dogs/*/*", ["[Filtered]", "1121"], {}),
        ),
        URLTestCase(
            "https://[Redacted IP]/dogs/1231",
            True,
            "[Redacted IP]",
            ("https://[Redacted IP]/dogs/*", ["1231"], {}),
        ),
        URLTestCase(
            "https://[dogs].are.great/dogs/908",
            True,
            "[dogs].are.great",
            ("https://[dogs].are.great/dogs/*", ["908"], {}),
        ),
        URLTestCase(
            "https://[Filtered]:8080/dogs/415",
            True,
            "[Filtered]:8080",
            ("https://[Filtered]:8080/dogs/*", ["415"], {}),
        ),
        URLTestCase(
            "https://user:[Filtered]@dogs.are.great/x",
            True,
            "user:[Filtered]@dogs.are.great",
            ("https://user:[Filtered]@dogs.are.great/x", [], {}),
        ),
        URLTestCase(
            "https://user:[Filtered]@[4:15::9:8]/x",
            True,
            "user:[Filtered]@[4:15::9:8]",
            ("https://user:[Filtered]@[4:15::9:8]/x", [], {}),
        ),
        URLTestCase(
            "https://[int]:[int]@dogs.are.great/x",
            True,
            "[int]:[int]@dogs.are.great",
            ("https://[int]:[int]@dogs.are.great/x", [], {}),
        ),
        URLTestCase(
            "https://[user]:[password]@dogs.are.great/x",
            True,
            "[user]:[password]@dogs.are.great",
            ("https://[user]:[password]@dogs.are.great/x", [], {}),
        ),
        URLTestCase(
            "https://[user]:[password]@[4:15::9:8]/x",
            True,
            "[user]:[password]@[4:15::9:8]",
            ("https://[user]:[password]@[4:15::9:8]/x", [], {}),
        ),
        URLTestCase(  # protocol-relative
            "//[Filtered]/dogs/2012",
            True,
            "[Filtered]",
            ("[Filtered]/dogs/*", ["2012"], {}),
        ),
        URLTestCase(  # a real IP address
            "https://[4:15::9:8]/dogs/2013",
            False,
            "[4:15::9:8]",
            ("https://[4:15::9:8]/dogs/*", ["2013"], {}),
        ),
        URLTestCase(  # a real IP address with a port
            "https://[4:15::9:8]:2013/dogs/2013",
            False,
            "[4:15::9:8]:2013",
            ("https://[4:15::9:8]:2013/dogs/*", ["2013"], {}),
        ),
        URLTestCase(  # a scrubbed bracketed IP address with a port
            "https://[[ip]]:2013/dogs/1121",
            True,
            "[[ip]]:2013",
            ("https://[[ip]]:2013/dogs/*", ["1121"], {}),
        ),
        URLTestCase(
            "https://dogs.are.great/dogs/[number]",
            False,
            "dogs.are.great",
            ("https://dogs.are.great/dogs/*", ["[number]"], {}),
        ),
        URLTestCase(
            "https://dogs.are.great/dogs/[filtered id]",
            False,
            "dogs.are.great",
            ("https://dogs.are.great/dogs/*", ["[filtered id]"], {}),
        ),
        URLTestCase(
            "https://dogs.are.great/dogs/1121",
            False,
            "dogs.are.great",
            ("https://dogs.are.great/dogs/*", ["1121"], {}),
        ),
        URLTestCase(
            "https://dogs.are.great/dogs/1231?year=2012",
            False,
            "dogs.are.great",
            ("https://dogs.are.great/dogs/*?year=*", ["1231"], {"year": ["2012"]}),
        ),
    ]

    @pytest.mark.parametrize("test_case", test_cases, ids=lambda test_case: test_case.url)
    def test_span_has_obfuscated_hostname(self, test_case: URLTestCase) -> None:
        span = create_span("http.client", 320415204, f"GET {test_case.url}")
        assert span_has_obfuscated_hostname(cast(Span, span)) == test_case.is_obfuscated

    @pytest.mark.parametrize("test_case", test_cases, ids=lambda test_case: test_case.url)
    def test_safer_urlparse(self, test_case: URLTestCase) -> None:
        assert safer_urlparse(test_case.url).netloc == test_case.netloc

    @pytest.mark.parametrize("test_case", test_cases, ids=lambda test_case: test_case.url)
    def test_parameterize_url_with_result(self, test_case: URLTestCase) -> None:
        parameterized_url, path_params, query_params = test_case.parameterization

        assert parameterize_url_with_result(test_case.url) == {
            "url": parameterized_url,
            "path_params": path_params,
            "query_params": query_params,
        }


class TestGetNumericValueFromSpan:
    @pytest.mark.parametrize(
        "test_case",
        [
            # Values which are already the type we want
            (1121, int, 1121),
            (12.31, float, 12.31),
            # Strings we can convert directly
            ("1121", int, 1121),
            ("12.31", float, 12.31),
            # Ints are fine when we want floats - they're just missing decimals. The reverse
            # generally isn't okay, since converting would lose data. The one exception is
            # whole-number floats, which convert just fine.
            (1121, float, 1121.0),
            (1231.0, int, 1231),
            (11.21, int, Exception),
            # All of the above still holds if the values start out as strings
            ("1121", float, 1121.0),
            ("1231.0", int, 1231),
            ("11.21", int, Exception),
            # Bools are technically ints, but they're not what we're after
            (True, int, Exception),
            (True, float, Exception),
            (False, int, Exception),
            (False, float, Exception),
            # Similarly, `NaN`-strings can be converted to floats, but also aren't what we want
            ("NaN", int, Exception),
            ("NaN", float, Exception),
            # Values which aren't numbers at all
            ("dogs", int, Exception),
            ("dogs", float, Exception),
            ("", int, Exception),
            ("", float, Exception),
            ({"maisey": 1231}, int, Exception),
            ({"maisey": 1231}, float, Exception),
            ([1231], int, Exception),
            ([1231], float, Exception),
        ],
        # Use `repr` here vs `str` because it will include string quotes in what it prints
        ids=lambda test_case: f"{repr(test_case[0])}-{test_case[1].__name__}",
    )
    def test_value_found(
        self,
        test_case: tuple[
            Any,  # value
            type[int] | type[float],  # number_type
            int | float | type[Exception],  # expected result
        ],
        mock_log_invalid_data: MagicMock,
    ) -> None:
        value, number_type, expected_result = test_case

        span = create_span("do.dog.stuff", data={"dogs_are_great": value})
        keys = ["dogs_are_great"]
        default = 0 if number_type is int else 0.0

        result_without_default = get_numeric_value_from_span(
            cast(Span, span), keys, "dog_detector", number_type
        )
        result_with_default = get_numeric_value_from_span(
            cast(Span, span), keys, "dog_detector", number_type, default=default
        )

        if expected_result is Exception:
            assert result_without_default is None
            assert result_with_default == default
            # Invalid data logging happens even when we have a default value to return
            assert mock_log_invalid_data.call_count == 2
        else:
            assert result_without_default == expected_result
            assert isinstance(result_without_default, number_type)
            assert result_with_default == expected_result
            assert isinstance(result_with_default, number_type)
            assert mock_log_invalid_data.call_count == 0

    @pytest.mark.parametrize(
        "data",
        [
            None,  # No span data
            {},  # Empty span data
            {"adopt_dont_shop": 1121},  # Span data exists but desired key doesn't
            {"dogs_are_great": None},  # Desired key exists but has no value
        ],
        ids=str,  # Force pytest to stringify the dict test cases
    )
    def test_value_not_found(
        self, data: dict[str, Any] | None, mock_log_invalid_data: MagicMock
    ) -> None:
        span = create_span("do.dog.stuff", data=data)
        keys = ["dogs_are_great"]

        # Returns the default value (if given) or `None` (if not)
        assert get_numeric_value_from_span(cast(Span, span), keys, "dog_detector", int) is None
        assert (
            get_numeric_value_from_span(cast(Span, span), keys, "dog_detector", int, default=1231)
            == 1231
        )
        # Either way, missing data isn't invalid data, so there's nothing to log
        assert mock_log_invalid_data.call_count == 0

    def test_uses_first_key_with_a_value(self, mock_log_invalid_data: MagicMock) -> None:
        span = create_span("do.dog.stuff", data={"adopt_dont_shop": 1121, "dogs_are_great": 1231})
        keys = ["dogs_are_great", "adopt_dont_shop"]

        assert get_numeric_value_from_span(cast(Span, span), keys, "dog_detector", int) == 1231
        assert mock_log_invalid_data.call_count == 0

    def test_falls_back_to_later_keys(self, mock_log_invalid_data: MagicMock) -> None:
        span = create_span("do.dog.stuff", data={"adopt_dont_shop": 1121})
        keys = ["dogs_are_great", "adopt_dont_shop"]

        assert get_numeric_value_from_span(cast(Span, span), keys, "dog_detector", int) == 1121
        assert mock_log_invalid_data.call_count == 0


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        ({"op": "db.redis"}, True),
        ({"op": "db.redis.command"}, True),
        ({"op": "db.query", "data": {"db.system.name": "redis"}}, True),
        ({"op": "db.query", "data": {"db.system": "redis"}}, True),
        ({"op": "db", "sentry_tags": {"system": "redis"}}, True),
        ({"op": "db.query", "data": {"db.system.name": "postgresql"}}, False),
        ({"op": "db.query"}, False),
        ({"op": "db", "data": None}, False),
    ],
)
def test_is_redis_span(span: Span, expected: bool) -> None:
    assert is_redis_span(span) is expected


class TestGetUrlFromSpan:
    def test_uses_url(self) -> None:
        span = create_span("http.client", data={"url": "https://dogs.com/dogs_are_great"})
        assert get_url_from_span(cast(Span, span)) == "https://dogs.com/dogs_are_great"

    def test_falls_back_to_url_full(self) -> None:
        span = create_span("http.client", data={"url.full": "https://dogs.com/dogs_are_great"})
        assert get_url_from_span(cast(Span, span)) == "https://dogs.com/dogs_are_great"

    def test_prefers_url_over_url_full(self) -> None:
        span = create_span(
            "http.client",
            data={
                "url": "https://dogs.com/dogs_are_great",
                "url.full": "https://dogs.com/adopt_dont_shop",
            },
        )
        assert get_url_from_span(cast(Span, span)) == "https://dogs.com/dogs_are_great"

    def test_appends_http_query(self) -> None:
        span = create_span(
            "http.client",
            data={"url": "https://dogs.com/dogs_are_great", "http.query": "trick=kangaroo"},
        )
        assert (
            get_url_from_span(cast(Span, span)) == "https://dogs.com/dogs_are_great?trick=kangaroo"
        )

    def test_appends_url_query(self) -> None:
        span = create_span(
            "http.client",
            data={"url.full": "https://dogs.com/dogs_are_great", "url.query": "trick=kangaroo"},
        )
        assert (
            get_url_from_span(cast(Span, span)) == "https://dogs.com/dogs_are_great?trick=kangaroo"
        )

    def test_prefers_url_query_over_http_query(self) -> None:
        span = create_span(
            "http.client",
            data={
                "url": "https://dogs.com/dogs_are_great",
                "url.query": "trick=kangaroo",
                "http.query": "trick=spin",
            },
        )
        assert (
            get_url_from_span(cast(Span, span)) == "https://dogs.com/dogs_are_great?trick=kangaroo"
        )
