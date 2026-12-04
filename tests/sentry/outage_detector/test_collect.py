from collections import Counter
from dataclasses import replace
from unittest import mock

import orjson
import pytest

from sentry.dependency_health import collect
from sentry.dependency_health.collect import (
    BatchCounts,
    CollectConfig,
    collect_config,
    count_span,
    count_spans,
    write_counts,
)
from sentry.spans.consumers.process.factory import DEPENDENCY_HEALTH_SPAN_DECODER
from sentry.testutils.helpers.options import override_options
from sentry.utils import redis

CONFIG = CollectConfig(window_seconds=30, rollout=1.0, redis_cluster="default")
COLLECT_OPTIONS = {
    "dependency_health.collect": True,
    "dependency_health.collect.rollout": 1.0,
    "dependency_health.window_seconds": 30,
}
END = 1700000000.0
NOW = END + 1
STRIPE_KEY = "dep-health:30:backend:stripe:1699999980"
BACKEND_VOLUME = "dep-health:30:backend:_volume:1699999980"


def _span(
    attributes: dict[str, object] | None = None, org_id: int = 1, end: float = END
) -> dict[str, object]:
    attrs = {
        "sentry.op": "http.client",
        "url.full": "https://api.stripe.com/v1/charges",
        "http.response.status_code": 200,
        "sentry.sdk.name": "sentry.python.django",
        **(attributes or {}),
    }
    return {
        "organization_id": org_id,
        "project_id": 12,
        "trace_id": "b" * 32,
        "span_id": "a" * 16,
        "start_timestamp": end - 1,
        "end_timestamp": end,
        "received": end + 1,
        "retention_days": 90,
        "status": "ok",
        "attributes": {
            name: {"type": "string", "value": value}
            for name, value in attrs.items()
            if value is not None
        },
    }


@pytest.mark.parametrize(
    "rollout,org_id,included",
    [(0.0, 100, False), (0.5, 149, True), (0.5, 150, False), (0.5, 49, True), (1.0, 99, True)],
)
def test_rollout_includes(rollout: float, org_id: int, included: bool) -> None:
    assert replace(CONFIG, rollout=rollout).includes(org_id) is included


def test_collect_config() -> None:
    with override_options({**COLLECT_OPTIONS, "dependency_health.collect": False}):
        assert collect_config() is None
    with override_options({**COLLECT_OPTIONS, "dependency_health.window_seconds": 0}):
        assert collect_config() is None
    with override_options(
        {
            **COLLECT_OPTIONS,
            "dependency_health.collect.rollout": 0.25,
            "dependency_health.window_seconds": 10,
        }
    ):
        assert collect_config() == CollectConfig(
            window_seconds=10, rollout=0.25, redis_cluster="default"
        )


@pytest.mark.parametrize(
    "span,fields,volume,skipped",
    [
        (_span(), {(STRIPE_KEY, "1:12:ok:1")}, {BACKEND_VOLUME}, {}),
        (
            _span({"http.response.status_code": 503}),
            {(STRIPE_KEY, "1:12:5xx:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"http.response.status_code": None, "sentry.status_code": "502"}),
            {(STRIPE_KEY, "1:12:5xx:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"http.response.status_code": None}),
            {(STRIPE_KEY, "1:12:no_resp:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"sentry.client_sample_rate": 0.1}),
            {(STRIPE_KEY, "1:12:ok:10")},
            {BACKEND_VOLUME},
            {},
        ),
        (_span(end=END + 9.9), {(STRIPE_KEY, "1:12:ok:1")}, {BACKEND_VOLUME}, {}),
        (
            _span(end=END + 10),
            {("dep-health:30:backend:stripe:1700000010", "1:12:ok:1")},
            {"dep-health:30:backend:_volume:1700000010"},
            {},
        ),
        (
            _span({"sentry.sdk.name": "sentry.cocoa"}),
            {("dep-health:30:mobile:stripe:1699999980", "1:12:ok:1")},
            {"dep-health:30:mobile:_volume:1699999980"},
            {},
        ),
        (
            _span({"sentry.sdk.name": None, "sentry.platform": "python"}),
            {(STRIPE_KEY, "1:12:ok:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (_span({"sentry.op": "db"}), set(), set(), {}),
        (_span({"sentry.op": None}), set(), set(), {}),
        ({**_span(), "attributes": None}, set(), set(), {}),
        (_span({"url.full": None}), set(), set(), {"no_url": 1}),
        (_span({"url.full": "https://example.com/"}), set(), set(), {"not_listed": 1}),
        (_span({"sentry.sdk.name": None}), set(), set(), {"no_sdk_or_platform": 1}),
        (_span(end=NOW - 15 * 60 - 1), set(), set(), {"too_old": 1}),
        (_span(end=NOW + 61), set(), set(), {"future": 1}),
    ],
)
def test_count_span(
    span: dict[str, object],
    fields: set[tuple[str, str]],
    volume: set[str],
    skipped: dict[str, int],
) -> None:
    counts = BatchCounts()
    count_span(counts, CONFIG, DEPENDENCY_HEALTH_SPAN_DECODER.decode(orjson.dumps(span)), now=NOW)
    assert set(counts.fields) == fields
    assert set(counts.volume) == volume
    assert counts.skipped == Counter(skipped)


def test_count_span_outside_rollout() -> None:
    counts = BatchCounts()
    count_span(
        counts,
        replace(CONFIG, rollout=0.5),
        DEPENDENCY_HEALTH_SPAN_DECODER.decode(orjson.dumps(_span(org_id=50))),
        NOW,
    )
    assert counts == BatchCounts()


@pytest.mark.parametrize("age,late", [(30 + 180, 0), (30 + 181, 1)])
def test_count_span_counts_late_spans(age: int, late: int) -> None:
    counts = BatchCounts()
    span = DEPENDENCY_HEALTH_SPAN_DECODER.decode(orjson.dumps(_span(end=1699999980.0)))
    count_span(counts, CONFIG, span, now=1699999980.0 + age)
    assert counts.late == late
    assert len(counts.fields) == 1


@pytest.mark.parametrize("cluster", ["default", "cluster"])
def test_write_counts_with_ttl(cluster: str) -> None:
    client = redis.redis_clusters.get(cluster)
    openai_key = "dep-health:30:backend:openai:1699999980"
    client.delete(STRIPE_KEY, openai_key, BACKEND_VOLUME)
    try:
        write_counts(
            cluster,
            {
                (STRIPE_KEY, "1:12:ok:1"): 2,
                (STRIPE_KEY, "2:13:5xx:10"): 1,
                (openai_key, "1:12:ok:1"): 1,
            },
            {BACKEND_VOLUME: 4},
        )
        assert client.hgetall(STRIPE_KEY) == {"1:12:ok:1": "2", "2:13:5xx:10": "1"}
        assert client.hgetall(openai_key) == {"1:12:ok:1": "1"}
        assert client.get(BACKEND_VOLUME) == "4"
        for key in (STRIPE_KEY, openai_key, BACKEND_VOLUME):
            assert 0 < client.ttl(key) <= 900

        write_counts(cluster, {(STRIPE_KEY, "1:12:ok:1"): 1}, {})
        assert client.hget(STRIPE_KEY, "1:12:ok:1") == "3"
    finally:
        client.delete(STRIPE_KEY, openai_key, BACKEND_VOLUME)


def test_every_write_pushes_the_ttl_out() -> None:
    client = redis.redis_clusters.get("default")
    client.delete(STRIPE_KEY, BACKEND_VOLUME)
    try:
        write_counts("default", {(STRIPE_KEY, "1:12:ok:1"): 1}, {BACKEND_VOLUME: 1})
        client.expire(STRIPE_KEY, 100)
        client.expire(BACKEND_VOLUME, 100)

        write_counts("default", {(STRIPE_KEY, "1:12:ok:1"): 1}, {BACKEND_VOLUME: 1})
        assert client.ttl(STRIPE_KEY) > 100
        assert client.ttl(BACKEND_VOLUME) > 100
    finally:
        client.delete(STRIPE_KEY, BACKEND_VOLUME)


def test_count_spans_keeps_counting_after_an_error() -> None:
    spans = [DEPENDENCY_HEALTH_SPAN_DECODER.decode(orjson.dumps(_span())) for _ in range(3)]
    with mock.patch.object(
        collect, "count_span", side_effect=[None, ValueError("boom"), None]
    ) as counted:
        count_spans(CONFIG, spans, NOW)
    assert counted.call_count == 3
