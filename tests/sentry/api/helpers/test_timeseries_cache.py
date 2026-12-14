from datetime import datetime, timedelta, timezone
from typing import Any
from unittest import mock

import pytest
from django.http import QueryDict

from sentry.api.helpers.timeseries_cache import (
    TimeseriesCache,
    cache_candidate,
    complete_through_cache_key,
    create_cache_key,
    drop_cached_series,
    inspect_cached_series,
    merge_from_for_cached_series,
    read_timeseries_cache,
    read_top_events_cache,
    top_events_cache_key,
    update_complete_through_cache,
    update_result_with_cache,
)
from sentry.search.eap.types import AdditionalQueries, EAPResponse
from sentry.search.events.types import SnubaParams
from sentry.snuba import discover
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all

NOW = datetime(2024, 1, 2, 12, 0, 0, tzinfo=timezone.utc)


def stats_period_request() -> Any:
    query = QueryDict(mutable=True)
    query["statsPeriod"] = "6h"
    return mock.Mock(GET=query)


def absolute_request() -> Any:
    query = QueryDict(mutable=True)
    query["start"] = "2024-01-02T06:00:00"
    query["end"] = "2024-01-02T12:00:00"
    return mock.Mock(GET=query)


def window_ending(end: datetime) -> SnubaParams:
    return SnubaParams(start=end - timedelta(hours=6), end=end)


def test_legacy_dataset_is_not_cache_candidate() -> None:
    request = stats_period_request()
    params = window_ending(NOW)
    assert not cache_candidate(request, discover, None, AdditionalQueries(), params, 60)
    assert cache_candidate(request, Spans, None, AdditionalQueries(), params, 60)


def test_additional_query_is_not_cache_candidate() -> None:
    assert not cache_candidate(
        stats_period_request(),
        Spans,
        None,
        AdditionalQueries(span=["is_starred_transaction:true"]),
        window_ending(NOW),
        60,
    )


@pytest.mark.parametrize(
    ("end", "rollup", "expected"),
    [
        pytest.param(NOW, 60, True, id="ends now"),
        pytest.param(NOW - timedelta(seconds=16), 60, True, id="ends seconds ago"),
        pytest.param(NOW + timedelta(minutes=5), 60, True, id="ends in the future"),
        pytest.param(NOW - timedelta(seconds=90), 30, True, id="ingestion delay is the minimum"),
        pytest.param(NOW - timedelta(minutes=2), 60, True, id="two buckets ago"),
        pytest.param(NOW - timedelta(minutes=3), 60, False, id="three buckets ago"),
        pytest.param(NOW - timedelta(hours=1), 1800, True, id="two large buckets ago"),
        pytest.param(NOW - timedelta(days=1), 3600, False, id="ends yesterday"),
    ],
)
def test_absolute_window_is_cache_candidate_when_it_ends_near_now(
    end: datetime, rollup: int, expected: bool
) -> None:
    with freeze_time(NOW):
        candidate = cache_candidate(
            absolute_request(), Spans, None, AdditionalQueries(), window_ending(end), rollup
        )
    assert candidate is expected


@mock.patch("sentry.api.helpers.timeseries_cache.sentry_sdk.set_attribute")
def test_ends_near_now_sets_attribute(set_attribute: mock.MagicMock) -> None:
    with freeze_time(NOW):
        assert cache_candidate(
            absolute_request(), Spans, None, AdditionalQueries(), window_ending(NOW), 60
        )
    set_attribute.assert_called_once_with("query.cache.ends_near_now", "true")


@mock.patch("sentry.api.helpers.timeseries_cache.sentry_sdk.set_attribute")
def test_stats_period_does_not_set_ends_near_now(set_attribute: mock.MagicMock) -> None:
    with freeze_time(NOW):
        assert cache_candidate(
            stats_period_request(), Spans, None, AdditionalQueries(), window_ending(NOW), 60
        )
    set_attribute.assert_not_called()


def test_stats_period_is_cache_candidate_whatever_the_end() -> None:
    with freeze_time(NOW):
        assert cache_candidate(
            stats_period_request(),
            Spans,
            None,
            AdditionalQueries(),
            window_ending(NOW - timedelta(days=1)),
            60,
        )


def test_recent_absolute_window_still_needs_a_cacheable_query() -> None:
    params = window_ending(NOW)
    with freeze_time(NOW):
        assert not cache_candidate(
            absolute_request(), discover, None, AdditionalQueries(), params, 60
        )
        assert not cache_candidate(
            absolute_request(), Spans, timedelta(days=1), AdditionalQueries(), params, 60
        )
        assert not cache_candidate(
            absolute_request(),
            Spans,
            None,
            AdditionalQueries(span=["is_starred_transaction:true"]),
            params,
            60,
        )


@pytest.mark.parametrize(
    ("cached", "stored_window", "expected", "expected_window"),
    [
        pytest.param(None, None, 3600, 3600, id="new_series"),
        pytest.param(
            [{"time": 0, "count()": 1}], 3 * 3600, 3 * 3600, 3 * 3600, id="longer_stored_window"
        ),
        pytest.param([{"time": 0, "count()": 1}], 600, 3600, 3600, id="shorter_stored_window"),
        pytest.param([{"time": 0, "count()": 1}], None, 3600, 3600, id="no_stored_window"),
        pytest.param(
            [{"time": 0, "count()": 1}], 24 * 3600, 4 * 3600, 24 * 3600, id="capped_by_option"
        ),
        pytest.param(None, 24 * 3600, 3600, 3600, id="replaced_series"),
    ],
)
@django_db_all
def test_update_result_with_cache_ttl_follows_longest_window(
    cached: list[dict[str, Any]] | None,
    stored_window: int | None,
    expected: int,
    expected_window: int,
) -> None:
    params = SnubaParams(start=NOW - timedelta(hours=1), end=NOW)
    result = mock.Mock()
    result.data = {"data": [{"time": int(NOW.timestamp()), "count()": 1}]}

    with (
        override_options({"explore.incremental-timeseries.cache-ttl-seconds": 4 * 60 * 60}),
        mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set") as cache_set,
        mock.patch(
            "sentry.api.helpers.timeseries_cache.sentry_sdk.metrics.distribution"
        ) as distribution,
    ):
        update_result_with_cache(
            TimeseriesCache(
                candidate=True,
                cache_key="incremental_timeseries:test",
                cached=cached,
                cached_timestamps=[0] if cached else None,
                window=stored_window,
            ),
            result,
            params,
        )

    assert cache_set.call_args.kwargs["timeout"] == expected
    assert cache_set.call_args.args[1]["window"] == expected_window
    distribution.assert_any_call(
        "events.timeseries.cache.ttl",
        expected,
        unit="second",
        attributes={"merged": cached is not None},
    )


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        pytest.param(
            ({"query": 'span.description:"{foo}"'}, None, 60),
            ({"query": "transaction:bar"}, None, 60),
            False,
            id="query",
        ),
        pytest.param(
            ({"query": "", "start": "2024-01-01"}, None, 60),
            ({"query": "", "start": "2024-02-01"}, None, 60),
            True,
            id="start",
        ),
        pytest.param(
            ({"query": "", "start": "2024-01-01"}, None, 60),
            ({"query": "", "start": "2024-01-01", "extrapolationMode": "server"}, None, 60),
            False,
            id="extra-param",
        ),
        pytest.param(
            ({"query": ""}, "prod", 3600),
            ({"query": ""}, "dev", 3600),
            False,
            id="environment",
        ),
    ],
)
def test_create_cache_key(
    left: tuple[dict[str, str], str | None, int],
    right: tuple[dict[str, str], str | None, int],
    same: bool,
) -> None:
    def make_cache_key(query_params: dict[str, str], environment: str | None, rollup: int) -> str:
        params = SnubaParams()
        if environment is not None:
            env = mock.Mock()
            env.name = environment
            params = SnubaParams(environments=[env])
        query = QueryDict(mutable=True)
        for key, value in query_params.items():
            query[key] = value
        return create_cache_key(mock.Mock(GET=query), params, rollup)

    left_key = make_cache_key(*left)
    right_key = make_cache_key(*right)
    assert left_key.startswith("incremental_timeseries:")
    assert complete_through_cache_key(left_key) == f"complete_through:{left_key}"
    assert (left_key == right_key) is same


def test_merge_from_uses_complete_through_when_present() -> None:
    timestamps = [1000 + 60 * index for index in range(10)]
    with mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get", return_value=1480):
        assert merge_from_for_cached_series(timestamps, 60, "test") == 1420
    with mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get", return_value=None):
        assert merge_from_for_cached_series(timestamps, 60, "test") == timestamps[-3]
        assert merge_from_for_cached_series(timestamps[:2], 60, "test") is None
    with mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get", return_value=2000):
        assert merge_from_for_cached_series(timestamps, 60, "test") == timestamps[-1]


def test_inspect_cached_series_reads_complete_through_sibling() -> None:
    cache_key = "incremental_timeseries:test"
    rows = [{"time": 1000 + 60 * index, "count()": index} for index in range(10)]
    params = SnubaParams(
        start=datetime.fromtimestamp(1000, tz=timezone.utc),
        end=datetime.fromtimestamp(1600, tz=timezone.utc),
    )

    def fake_get(key: str, *args: Any, **kwargs: Any) -> Any:
        if key == cache_key:
            return {"rows": rows, "routing_hint": "hint"}
        if key == complete_through_cache_key(cache_key):
            return 1480
        return None

    with mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get", side_effect=fake_get):
        state, filter_start = inspect_cached_series(cache_key, params, 60)

    assert state.merge_from == 1420
    assert filter_start == datetime.fromtimestamp(1420, tz=timezone.utc)


def test_inspect_cached_series_falls_back_without_complete_through() -> None:
    cache_key = "incremental_timeseries:test"
    rows = [{"time": 1000 + 60 * index, "count()": index} for index in range(10)]
    params = SnubaParams(
        start=datetime.fromtimestamp(1000, tz=timezone.utc),
        end=datetime.fromtimestamp(1600, tz=timezone.utc),
    )

    def fake_get(key: str, *args: Any, **kwargs: Any) -> Any:
        if key == cache_key:
            return {"rows": rows, "routing_hint": "hint"}
        return None

    with mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get", side_effect=fake_get):
        state, filter_start = inspect_cached_series(cache_key, params, 60)

    assert state.merge_from == rows[-3]["time"]
    assert filter_start == datetime.fromtimestamp(rows[-3]["time"], tz=timezone.utc)


@pytest.mark.parametrize(
    ("row_count", "start", "stored_hint", "expected_hint", "expected_filter_start"),
    [
        pytest.param(10, 1000, "hint", "hint", 1420, id="refresh reads the stored tier"),
        pytest.param(3, 1000, "hint", "hint", None, id="full query reads the stored tier"),
        pytest.param(10, 940, "hint", None, None, id="earlier start picks a new tier"),
        pytest.param(10, 1000, None, None, None, id="no stored hint runs a full query"),
    ],
)
def test_read_timeseries_cache_routing_hint(
    row_count: int,
    start: int,
    stored_hint: str | None,
    expected_hint: str | None,
    expected_filter_start: int | None,
) -> None:
    rows = [{"time": 1000 + 60 * index, "count()": index} for index in range(row_count)]
    params = SnubaParams(
        start=datetime.fromtimestamp(start, tz=timezone.utc),
        end=datetime.fromtimestamp(1600, tz=timezone.utc),
    )

    def fake_get(key: str, *args: Any, **kwargs: Any) -> Any:
        if key.startswith("incremental_timeseries:"):
            return {"rows": rows, "routing_hint": stored_hint}
        return None

    with mock.patch("sentry.api.helpers.timeseries_cache.default_cache.get", side_effect=fake_get):
        loaded = read_timeseries_cache(
            disabled_reason=None,
            request=stats_period_request(),
            dataset=Spans,
            rollup=60,
            top_events=0,
            comparison_delta=None,
            snuba_params=params,
            additional_queries=AdditionalQueries(),
        )

    assert loaded.routing_hint == expected_hint
    assert loaded.filter_start == (
        datetime.fromtimestamp(expected_filter_start, tz=timezone.utc)
        if expected_filter_start is not None
        else None
    )


def test_drop_cached_series() -> None:
    loaded = TimeseriesCache(
        candidate=True,
        cache_key="incremental_timeseries:test",
        cached=[{"time": 1000, "count()": 1}],
        cached_timestamps=[1000],
        filter_start=datetime.fromtimestamp(1000, tz=timezone.utc),
        merge_from=1000,
        routing_hint="hint",
    )

    assert drop_cached_series(loaded) == TimeseriesCache(
        candidate=True, cache_key="incremental_timeseries:test"
    )


@pytest.mark.parametrize(
    ("complete_through", "expected"),
    [
        pytest.param(1540.0, {"complete_through:incremental_timeseries:test": 1540.0}, id="set"),
        pytest.param(None, {}, id="clear"),
    ],
)
@django_db_all
def test_update_complete_through_cache(
    complete_through: float | None, expected: dict[str, Any]
) -> None:
    cache_key = "incremental_timeseries:test"
    stored: dict[str, Any] = {complete_through_cache_key(cache_key): 1480}

    def record_set(key: str, value: Any, timeout: int | None = None) -> None:
        stored[key] = value

    def record_delete(key: str) -> None:
        stored.pop(key, None)

    with (
        mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set", side_effect=record_set),
        mock.patch(
            "sentry.api.helpers.timeseries_cache.default_cache.delete", side_effect=record_delete
        ),
    ):
        update_complete_through_cache(
            TimeseriesCache(candidate=True, cache_key=cache_key), complete_through
        )

    assert stored == expected


@django_db_all
def test_update_result_with_cache_leaves_stored_cutoff_alone() -> None:
    cache_key = "incremental_timeseries:test"
    rows = [{"time": 1000 + 60 * index, "count()": index} for index in range(10)]
    params = SnubaParams(
        start=datetime.fromtimestamp(1000, tz=timezone.utc),
        end=datetime.fromtimestamp(1540, tz=timezone.utc),
    )
    result = mock.Mock()
    result.data = {"data": list(rows)}

    with (
        mock.patch("sentry.api.helpers.timeseries_cache.default_cache.set") as cache_set,
        mock.patch("sentry.api.helpers.timeseries_cache.default_cache.delete") as cache_delete,
    ):
        update_result_with_cache(
            TimeseriesCache(candidate=True, cache_key=cache_key), result, params
        )

    assert [call.args[0] for call in cache_set.call_args_list] == [cache_key]
    assert cache_delete.call_count == 0


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        pytest.param(
            (["foo", "bar"], "foo"),
            (["foo", "bar"], "foo"),
            True,
            id="same",
        ),
        pytest.param(
            (["foo", "bar"], "foo"),
            (["foo", "bar"], "bar"),
            False,
            id="series",
        ),
        pytest.param(
            (["foo", "bar"], "Other"),
            (["foo", "baz"], "Other"),
            False,
            id="top-events",
        ),
        pytest.param(
            (["foo", "bar"], "Other"),
            (["bar", "foo"], "Other"),
            False,
            id="order",
        ),
    ],
)
def test_top_events_cache_key(
    left: tuple[list[str], str],
    right: tuple[list[str], str],
    same: bool,
) -> None:
    def make_cache_key(transactions: list[str], result_key: str) -> str:
        top_events: EAPResponse = {
            "data": [{"transaction": transaction} for transaction in transactions],
            "meta": {"fields": {}},
            "confidence": [],
        }
        return top_events_cache_key(
            "incremental_timeseries:test", top_events, ["transaction"], result_key
        )

    left_key = make_cache_key(*left)
    right_key = make_cache_key(*right)
    assert left_key.startswith("incremental_timeseries_top:")
    assert (left_key == right_key) is same


@pytest.mark.parametrize(
    ("cached_series", "expected_filter_start"),
    [
        pytest.param(
            ["foo", "bar", "Other"],
            datetime.fromtimestamp(1420, tz=timezone.utc),
            id="all-cached",
        ),
        pytest.param(["foo", "bar"], None, id="other-missing"),
        pytest.param([], None, id="none-cached"),
    ],
)
def test_read_top_events_cache(
    cached_series: list[str], expected_filter_start: datetime | None
) -> None:
    cache_key = "incremental_timeseries:test"
    top_events: EAPResponse = {
        "data": [{"transaction": "foo"}, {"transaction": "bar"}],
        "meta": {"fields": {}, "routing_hint": "hint"},
        "confidence": [],
    }
    rows = [{"time": 1000 + 60 * index, "count()": index} for index in range(10)]
    params = SnubaParams(
        start=datetime.fromtimestamp(1000, tz=timezone.utc),
        end=datetime.fromtimestamp(1600, tz=timezone.utc),
    )
    stored = {
        top_events_cache_key(cache_key, top_events, ["transaction"], result_key): {
            "rows": rows,
            "routing_hint": "hint",
        }
        for result_key in cached_series
    }

    with mock.patch(
        "sentry.api.helpers.timeseries_cache.default_cache.get",
        side_effect=lambda key, *args, **kwargs: stored.get(key),
    ):
        series_caches, filter_start = read_top_events_cache(
            TimeseriesCache(candidate=True, cache_key=cache_key),
            top_events,
            ["transaction", "count()"],
            True,
            params,
            60,
        )

    assert list(series_caches) == ["foo", "bar", "Other"]
    assert [series_cache.is_other for series_cache in series_caches.values()] == [
        False,
        False,
        True,
    ]
    assert filter_start == expected_filter_start
    assert all(
        series_cache.filter_start == expected_filter_start
        for series_cache in series_caches.values()
    )
    # Top events don't pin a tier.
    assert all(series_cache.routing_hint is None for series_cache in series_caches.values())
