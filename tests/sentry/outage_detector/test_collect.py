import random
import threading
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from unittest import mock

import meteorjson as orjson
import pytest
from arroyo.backends.kafka import KafkaPayload
from arroyo.processing.strategies.batching import ValuesBatch
from arroyo.types import BrokerValue, Message, Partition, Topic, Value
from django.test import override_settings

from sentry.outage_detector import collect
from sentry.outage_detector.classify import SkipReason
from sentry.outage_detector.collect import (
    MAX_PENDING_AGES,
    MAX_PENDING_KEYS,
    NO_RESP_LOG_RATE,
    NO_URL_LOG_RATE,
    UNLISTED_SDK_LOG_RATE,
    BatchCounts,
    CollectConfig,
    CountFlusher,
    collect_config,
    count_span,
    count_spans,
)
from sentry.outage_detector.outcomes import Outcome
from sentry.spans.buffer import SpansBuffer
from sentry.spans.buffer_types import Span
from sentry.spans.consumers.process import factory
from sentry.spans.consumers.process.factory import OUTAGE_DETECTOR_SPAN_DECODER
from sentry.testutils.helpers.options import override_options
from sentry.utils import redis
from tests.sentry.spans.test_buffer import DEFAULT_OPTIONS

CONFIG = CollectConfig(
    window_seconds=30, rollout=1.0, flush_interval_seconds=1.0, domain_sample_rate=0.0
)
COLLECT_OPTIONS = {
    "outage_detector.collect": True,
    "outage_detector.collect.rollout": 1.0,
    "outage_detector.collect.flush_interval_seconds": 1.0,
    "outage_detector.window_seconds": 30,
    "outage_detector.domain_ranking.sample_rate": 0.0,
}
END = 1700000000.0
NOW = END + 1
STRIPE_KEY = "outage-detector:30:backend:stripe:1699999980"
BACKEND_VOLUME = "outage-detector:30:backend:_volume:1699999980"
S3_KEY = "outage-detector:30:backend:aws/s3/us-east-1:1699999980"


def _span(
    attributes: Mapping[str, object] | None = None, org_id: int = 1, end: float = END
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
    with override_options({**COLLECT_OPTIONS, "outage_detector.collect": False}):
        assert collect_config() is None
    with override_options({**COLLECT_OPTIONS, "outage_detector.window_seconds": 0}):
        assert collect_config() is None
    with override_options(
        {
            **COLLECT_OPTIONS,
            "outage_detector.collect.rollout": 0.25,
            "outage_detector.window_seconds": 10,
            "outage_detector.collect.flush_interval_seconds": 2.0,
            "outage_detector.domain_ranking.sample_rate": 0.01,
        }
    ):
        assert collect_config() == CollectConfig(
            window_seconds=10,
            rollout=0.25,
            flush_interval_seconds=2.0,
            domain_sample_rate=0.01,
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
        # Timeouts are often marked cancelled too, so these still count.
        *(
            (
                _span({**attributes, "sentry.status": "cancelled"}),
                {(STRIPE_KEY, "1:12:no_resp:1")},
                {BACKEND_VOLUME},
                {},
            )
            for attributes in (
                {"http.response.status_code": None},
                {"http.response.status_code": 0},
            )
        ),
        *(
            (_span(attributes), set(), set(), {"scrubbed_status": 1})
            for attributes in (
                {"http.response.status_code": "[Filtered]"},
                {"http.response.status_code": "[REDACTED]", "sentry.status": "cancelled"},
                {"http.response.status_code": None, "sentry.status_code": "[redacted]"},
            )
        ),
        (
            _span({"http.response.status_code": "[Filtered]", "sentry.status_code": "503"}),
            {(STRIPE_KEY, "1:12:5xx:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"http.response.status_code": "timeout"}),
            {(STRIPE_KEY, "1:12:no_resp:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"http.response.status_code": 503, "sentry.status": "cancelled"}),
            {(STRIPE_KEY, "1:12:5xx:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"http.response.status_code": None, "sentry.status": "internal_error"}),
            {(STRIPE_KEY, "1:12:no_resp:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"http.response.status_code": True, "sentry.status_code": "502"}),
            {(STRIPE_KEY, "1:12:5xx:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span({"http.response.status_code": False, "sentry.status_code": True}),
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
            {("outage-detector:30:backend:stripe:1700000010", "1:12:ok:1")},
            {"outage-detector:30:backend:_volume:1700000010"},
            {},
        ),
        (
            _span({"sentry.sdk.name": "sentry.cocoa"}),
            {("outage-detector:30:mobile:stripe:1699999980", "1:12:ok:1")},
            {"outage-detector:30:mobile:_volume:1699999980"},
            {},
        ),
        (
            _span({"sentry.sdk.name": None, "sentry.platform": "python"}),
            {(STRIPE_KEY, "1:12:ok:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span(
                {
                    "sentry.sdk.name": "sentry.javascript.nextjs",
                    "sentry.origin": "auto.http.otel.http",
                }
            ),
            {(STRIPE_KEY, "1:12:ok:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span(
                {
                    "sentry.sdk.name": "sentry.javascript.nextjs",
                    "sentry.origin": "auto.http.browser",
                }
            ),
            {("outage-detector:30:browser:stripe:1699999980", "1:12:ok:1")},
            {"outage-detector:30:browser:_volume:1699999980"},
            {},
        ),
        (_span({"sentry.op": "db"}), set(), set(), {}),
        (_span({"sentry.op": None}), set(), set(), {}),
        ({**_span(), "attributes": None}, set(), set(), {}),
        (_span({"url.full": None}), set(), set(), {"no_url": 1}),
        *(
            (
                _span({"url.full": None, **attributes}),
                {(STRIPE_KEY, "1:12:ok:1")},
                {BACKEND_VOLUME},
                {},
            )
            for attributes in (
                {"http.url": "https://api.stripe.com/v1/charges"},
                {"url": "https://api.stripe.com/v1/charges"},
                {"sentry.description": "POST https://api.stripe.com/v1/charges"},
                {
                    "url": "https://example.com/",
                    "sentry.description": "GET https://example.com/",
                    "http.url": "https://api.stripe.com/v1/charges",
                },
                {"http.url": 1, "url": "https://api.stripe.com/v1/charges"},
                {"url": 1, "sentry.description": "POST https://api.stripe.com/v1/charges"},
                {
                    "url": ["https://example.com/"],
                    "sentry.description": "POST https://api.stripe.com/v1/charges",
                },
            )
        ),
        (
            _span(
                {
                    "http.url": "https://example.com/",
                    "url": "https://example.com/",
                    "sentry.description": "GET https://example.com/",
                }
            ),
            {(STRIPE_KEY, "1:12:ok:1")},
            {BACKEND_VOLUME},
            {},
        ),
        *(
            (
                _span({"url.full": None, "sentry.description": description}),
                set(),
                set(),
                {"no_url": 1},
            )
            for description in (
                "GET /v1/charges",
                "get https://api.stripe.com/v1/charges",
                "https://api.stripe.com/v1/charges",
                "GET",
            )
        ),
        (_span({"url.full": "https://example.com/"}), set(), set(), {"not_listed": 1}),
        (_span({"sentry.sdk.name": None}), set(), set(), {"no_sdk_or_platform": 1}),
        (_span(end=NOW - 15 * 60 - 1), set(), set(), {"too_old": 1}),
        (_span(end=NOW + 61), set(), set(), {"future": 1}),
        (
            _span(
                {
                    "url.full": "https://s3.us-east-1.amazonaws.com/bucket/key",
                    "http.response.status_code": None,
                    "sentry.origin": "auto.http.boto3",
                }
            ),
            set(),
            set(),
            {"boto3_parent": 1},
        ),
        *(
            (
                _span(
                    {
                        "url.full": "https://s3.us-east-1.amazonaws.com/bucket/key",
                        "http.response.status_code": None,
                        "sentry.sdk.name": sdk_name,
                        "sentry.description": "aws.s3.GetObject",
                    }
                ),
                set(),
                set(),
                {"boto3_parent": 1},
            )
            for sdk_name in ("sentry.python", "sentry.python.aws_lambda")
        ),
        (
            _span(
                {
                    "url.full": None,
                    "http.response.status_code": 200,
                    "sentry.sdk.name": "sentry.python.aws_lambda",
                    "sentry.description": "GET https://s3.us-east-1.amazonaws.com/bucket/key",
                }
            ),
            {(S3_KEY, "1:12:ok:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span(
                {
                    "url.full": "https://s3.us-east-1.amazonaws.com/bucket/key",
                    "http.response.status_code": None,
                    "sentry.sdk.name": "sentry.python",
                    "sentry.origin": "manual",
                    "sentry.description": "aws.s3.GetObject",
                }
            ),
            {(S3_KEY, "1:12:no_resp:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span(
                {
                    "url.full": "https://s3.us-east-1.amazonaws.com/bucket/key",
                    "http.response.status_code": None,
                    "sentry.sdk.name": "sentry.javascript.node",
                    "sentry.description": "aws.s3.GetObject",
                }
            ),
            {(S3_KEY, "1:12:no_resp:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span(
                {
                    "url.full": "https://s3.us-east-1.amazonaws.com/bucket/key",
                    "http.response.status_code": 404,
                    "sentry.origin": "auto.http.stdlib.httplib",
                }
            ),
            {(S3_KEY, "1:12:4xx:1")},
            {BACKEND_VOLUME},
            {},
        ),
        (
            _span(
                {
                    "url.full": "https://s3.us-east-1.amazonaws.com/bucket/key",
                    "http.response.status_code": 200,
                    "sentry.origin": "auto.http.stdlib.httplib",
                }
            ),
            {(S3_KEY, "1:12:ok:1")},
            {BACKEND_VOLUME},
            {},
        ),
    ],
)
def test_count_span(
    span: dict[str, object],
    fields: set[tuple[str, str]],
    volume: set[str],
    skipped: dict[str, int],
) -> None:
    counts = BatchCounts()
    count_span(counts, CONFIG, OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(span)), now=NOW)
    assert set(counts.fields) == fields
    assert set(counts.volume) == volume
    assert counts.skipped == Counter(skipped)


def test_count_span_outside_rollout() -> None:
    counts = BatchCounts()
    count_span(
        counts,
        replace(CONFIG, rollout=0.5),
        OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(_span(org_id=50))),
        NOW,
    )
    assert counts == BatchCounts()


@pytest.mark.parametrize("age,late", [(30 + 180, 0), (30 + 181, 1)])
def test_count_span_counts_late_spans(age: int, late: int) -> None:
    counts = BatchCounts()
    span = OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(_span(end=1699999980.0)))
    count_span(counts, CONFIG, span, now=1699999980.0 + age)
    assert counts.late == late
    assert len(counts.fields) == 1


def test_count_span_counts_calls_by_vendor() -> None:
    counts = BatchCounts()
    for span in (
        _span(),
        _span(),
        _span({"http.response.status_code": 503}),
        _span({"url.full": "https://s3.us-east-1.amazonaws.com/bucket/key"}),
        _span({"sentry.sdk.name": "sentry.cocoa"}),
        _span({"url.full": "https://example.com/"}),
    ):
        count_span(counts, CONFIG, OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(span)), NOW)
    assert counts.calls == Counter(
        {
            ("backend", Outcome.OK, "stripe"): 2,
            ("backend", Outcome.SERVER_ERROR, "stripe"): 1,
            ("backend", Outcome.OK, "aws"): 1,
            ("mobile", Outcome.OK, "stripe"): 1,
        }
    )


@pytest.mark.parametrize("rate,ages", [(1.0, [("backend", Outcome.OK, 1.0)]), (0.0, [])])
def test_count_span_samples_call_age(rate: float, ages: list[tuple[str, Outcome, float]]) -> None:
    counts = BatchCounts()
    span = OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(_span()))
    count_span(counts, replace(CONFIG, age_sample_rate=rate), span, NOW)
    assert counts.ages == ages


UNLISTED_SDK_LOG = "outage_detector.collect.sample.unlisted_sdk"
NO_RESP_LOG = "outage_detector.collect.sample.no_resp"
NO_URL_LOG = "outage_detector.collect.sample.no_url"
UNLISTED_SDK_SPAN = _span({"sentry.sdk.name": "sentry.native.unreal"})
NO_RESP_SPAN = _span({"http.response.status_code": None})
NO_URL_SPAN = _span({"url.full": None})


def _sample_logs(
    caplog: pytest.LogCaptureFixture,
    *spans: dict[str, object],
    random_value: float = 0.0,
    now: float = NOW,
) -> list[dict[str, object]]:
    """Count the spans with a fixed random draw, and return what each sample log holds."""
    caplog.clear()
    with (
        caplog.at_level("INFO", logger=collect.logger.name),
        mock.patch.object(random, "random", return_value=random_value),
    ):
        for span in spans:
            decoded = OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(span))
            count_span(BatchCounts(), CONFIG, decoded, now)
    return [
        vars(r) for r in caplog.records if r.message in (UNLISTED_SDK_LOG, NO_RESP_LOG, NO_URL_LOG)
    ]


@pytest.mark.parametrize(
    "attributes,expected",
    [
        (
            {"sentry.sdk.name": "sentry.native.unreal"},
            {"reason": "unlisted_sdk_no_platform", "sdk_name": "sentry.native.unreal"},
        ),
        (
            {"sentry.sdk.name": "x" * 200},
            {"reason": "unlisted_sdk_no_platform", "sdk_name": "x" * 64},
        ),
        ({"sentry.sdk.name": None}, {"reason": "no_sdk_or_platform", "sdk_name": None}),
    ],
)
def test_count_span_logs_a_sample_of_unlisted_sdks(
    caplog: pytest.LogCaptureFixture,
    attributes: dict[str, object],
    expected: dict[str, object],
) -> None:
    (log,) = _sample_logs(caplog, _span(attributes))
    assert log["message"] == UNLISTED_SDK_LOG
    expected = {**expected, "platform": None, "organization_id": 1, "project_id": 12}
    assert {name: log[name] for name in expected} == expected


@pytest.mark.parametrize(
    "attributes,expected",
    [
        (
            {"http.response.status_code": None},
            {"http_response_status_code": None, "sentry_status_code": None},
        ),
        (
            {"http.response.status_code": 0},
            {"http_response_status_code": "0", "sentry_status_code": None},
        ),
        (
            {"http.response.status_code": None, "sentry.status_code": "timeout" * 20},
            {"http_response_status_code": None, "sentry_status_code": ("'" + "timeout" * 20)[:64]},
        ),
        (
            {"http.response.status_code": None, "sentry.status": "internal_error"},
            {
                "http_response_status_code": None,
                "sentry_status_code": None,
                "sentry_status": "internal_error",
            },
        ),
    ],
)
def test_count_span_logs_a_sample_of_no_resp_calls(
    caplog: pytest.LogCaptureFixture,
    attributes: dict[str, object],
    expected: dict[str, object],
) -> None:
    url = "https://s3.eu-central-1.amazonaws.com/bucket/key"
    (log,) = _sample_logs(
        caplog,
        _span(
            {
                **attributes,
                "url.full": url,
                "sentry.platform": "python",
                "sentry.origin": "auto.http.httpx",
            }
        ),
    )
    assert log["message"] == NO_RESP_LOG
    expected = {
        **expected,
        "sdk_name": "sentry.python.django",
        "platform": "python",
        "origin": "auto.http.httpx",
        "client_class": "backend",
        "dependency": "aws/s3/eu-central-1",
        "span_status": "ok",
        "duration_ms": 1000,
        "organization_id": 1,
        "project_id": 12,
        "trace_id": "b" * 32,
        "span_id": "a" * 16,
    }
    assert {name: log[name] for name in expected} == expected


def test_count_span_logs_a_sample_of_no_url_calls(caplog: pytest.LogCaptureFixture) -> None:
    (log,) = _sample_logs(
        caplog,
        _span(
            {
                "url.full": None,
                "sentry.platform": "csharp",
                "sentry.origin": "auto.http.client",
                "sentry.description": "GET /v1/charges",
                "sentry.status": "deadline_exceeded",
            }
        ),
    )
    assert log["message"] == NO_URL_LOG
    expected = {
        "sdk_name": "sentry.python.django",
        "platform": "csharp",
        "origin": "auto.http.client",
        "sentry_status": "deadline_exceeded",
        "organization_id": 1,
        "project_id": 12,
    }
    assert {name: log[name] for name in expected} == expected


def test_count_span_logs_nothing_when_not_sampled(caplog: pytest.LogCaptureFixture) -> None:
    assert _sample_logs(caplog, UNLISTED_SDK_SPAN, random_value=UNLISTED_SDK_LOG_RATE) == []
    assert _sample_logs(caplog, NO_RESP_SPAN, random_value=NO_RESP_LOG_RATE) == []
    assert _sample_logs(caplog, NO_URL_SPAN, random_value=NO_URL_LOG_RATE) == []
    # Other spans never log, whatever the draw.
    other = [_span(), _span({"url.full": "https://example.com/"})]
    assert _sample_logs(caplog, *other) == []


@pytest.mark.parametrize(
    "attributes",
    [
        {
            "sentry.sdk.name": "sentry.native.unreal",
            "url.full": "https://secret.example.com/secret",
        },
        {
            "http.response.status_code": None,
            "url.full": "https://secret.s3.eu-central-1.amazonaws.com/secret?token=secret",
        },
        {"url.full": None},
    ],
)
def test_sample_logs_leave_out_the_url_and_span_name(
    caplog: pytest.LogCaptureFixture, attributes: dict[str, object]
) -> None:
    span = _span({**attributes, "sentry.description": "GET secret"})
    (log,) = _sample_logs(caplog, {**span, "name": "GET secret"})
    assert "secret" not in repr(log)
    assert "amazonaws" not in repr(log)


def test_merge_drops_whole_batches_when_full() -> None:
    pending = BatchCounts(fields=Counter({("k", str(i)): 1 for i in range(MAX_PENDING_KEYS)}))
    pending.merge(
        BatchCounts(
            fields=Counter({("k", "0"): 2, ("k", "new"): 3}),
            volume=Counter({"v": 5}),
            skipped=Counter({SkipReason.NO_URL: 1}),
            calls=Counter({("backend", Outcome.OK, "stripe"): 5}),
            dropped=1,
        )
    )
    assert pending.fields[("k", "0")] == 1
    assert ("k", "new") not in pending.fields
    assert not pending.volume
    assert pending.dropped == 5 + 1
    assert pending.skipped == Counter({SkipReason.NO_URL: 1})
    assert pending.calls == Counter({("backend", Outcome.OK, "stripe"): 5})


def test_merge_adds_batches_below_the_cap() -> None:
    pending = BatchCounts(fields=Counter({("k", "0"): 1}), volume=Counter({"v": 1}))
    pending.merge(
        BatchCounts(fields=Counter({("k", "0"): 2, ("k", "1"): 1}), volume=Counter({"v": 3}))
    )
    assert pending.fields == Counter({("k", "0"): 3, ("k", "1"): 1})
    assert pending.volume == Counter({"v": 4})
    assert pending.dropped == 0


def test_merge_caps_sampled_ages() -> None:
    age = ("backend", Outcome.OK, 1.0)
    pending = BatchCounts(ages=[age] * (MAX_PENDING_AGES - 1))
    pending.merge(BatchCounts(ages=[age] * 3))
    assert len(pending.ages) == MAX_PENDING_AGES
    pending.merge(BatchCounts(ages=[age]))
    assert len(pending.ages) == MAX_PENDING_AGES


def test_flush_emits_calls_and_ages() -> None:
    flusher = CountFlusher(background=False)
    flusher.add(
        BatchCounts(
            calls=Counter(
                {("backend", Outcome.OK, "stripe"): 3, ("mobile", Outcome.SERVER_ERROR, "aws"): 1}
            ),
            ages=[("backend", Outcome.OK, 2.5), ("mobile", Outcome.SERVER_ERROR, 40.0)],
        ),
        CONFIG,
    )
    with mock.patch.object(collect, "metrics") as metrics:
        assert flusher.flush()
        assert flusher.flush()
    assert metrics.incr.call_args_list == [
        mock.call(
            "outage_detector.collect.calls",
            amount=3,
            tags={"class": "backend", "outcome": "ok", "vendor": "stripe"},
        ),
        mock.call(
            "outage_detector.collect.calls",
            amount=1,
            tags={"class": "mobile", "outcome": "5xx", "vendor": "aws"},
        ),
    ]
    assert metrics.distribution.call_args_list == [
        mock.call(
            "outage_detector.collect.call_age",
            2.5,
            tags={"class": "backend", "outcome": "ok"},
            unit="second",
        ),
        mock.call(
            "outage_detector.collect.call_age",
            40.0,
            tags={"class": "mobile", "outcome": "5xx"},
            unit="second",
        ),
    ]


def test_flush_logs_dropped_calls(caplog: pytest.LogCaptureFixture) -> None:
    flusher = CountFlusher(background=False)
    flusher.add(BatchCounts(dropped=4), CONFIG)
    with caplog.at_level("ERROR", logger=collect.logger.name):
        assert flusher.flush()
    (record,) = [r for r in caplog.records if r.message == "outage_detector.collect.dropped"]
    assert getattr(record, "dropped") == 4


def _flusher_with(counts: BatchCounts, config: CollectConfig = CONFIG) -> CountFlusher:
    flusher = CountFlusher(background=False)
    flusher.add(counts, config)
    return flusher


@pytest.mark.parametrize("cluster", ["default", "cluster"])
def test_flush_writes_counts_with_ttl(cluster: str) -> None:
    client = redis.redis_clusters.get(cluster)
    openai_key = "outage-detector:30:backend:openai:1699999980"
    client.delete(STRIPE_KEY, openai_key, BACKEND_VOLUME)

    flusher = _flusher_with(
        BatchCounts(
            fields=Counter(
                {
                    (STRIPE_KEY, "1:12:ok:1"): 2,
                    (STRIPE_KEY, "2:13:5xx:10"): 1,
                    (openai_key, "1:12:ok:1"): 1,
                }
            ),
            volume=Counter({BACKEND_VOLUME: 4}),
        )
    )
    try:
        with override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER=cluster):
            assert flusher.flush()
            assert client.hgetall(STRIPE_KEY) == {"1:12:ok:1": "2", "2:13:5xx:10": "1"}
            assert client.hgetall(openai_key) == {"1:12:ok:1": "1"}
            assert client.get(BACKEND_VOLUME) == "4"
            for key in (STRIPE_KEY, openai_key, BACKEND_VOLUME):
                assert 0 < client.ttl(key) <= 900

            flusher.add(BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:1"): 1})), CONFIG)
            assert flusher.flush()
            assert client.hget(STRIPE_KEY, "1:12:ok:1") == "3"
    finally:
        client.delete(STRIPE_KEY, openai_key, BACKEND_VOLUME)


def test_every_flush_pushes_the_ttl_out() -> None:
    client = redis.redis_clusters.get("default")
    client.delete(STRIPE_KEY, BACKEND_VOLUME)
    counts = BatchCounts(
        fields=Counter({(STRIPE_KEY, "1:12:ok:1"): 1}), volume=Counter({BACKEND_VOLUME: 1})
    )
    flusher = _flusher_with(counts)
    try:
        assert flusher.flush()
        client.expire(STRIPE_KEY, 100)
        client.expire(BACKEND_VOLUME, 100)

        flusher.add(counts, CONFIG)
        assert flusher.flush()
        assert client.ttl(STRIPE_KEY) > 100
        assert client.ttl(BACKEND_VOLUME) > 100
    finally:
        client.delete(STRIPE_KEY, BACKEND_VOLUME)


def test_failed_flush_drops_counts() -> None:
    flusher = _flusher_with(BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:1"): 1})))
    with override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER="missing"):
        assert not flusher.flush()

    flusher.add(BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:2"): 1})), CONFIG)
    assert flusher.flush()
    assert redis.redis_clusters.get("default").hgetall(STRIPE_KEY) == {"1:12:ok:2": "1"}


def test_add_returns_while_a_flush_is_stuck() -> None:
    flusher = _flusher_with(BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:1"): 1})))
    writing, release = threading.Event(), threading.Event()
    written: list[Mapping[tuple[str, str], int]] = []

    def stuck_write(
        cluster: str, fields: Mapping[tuple[str, str], int], volume: Mapping[str, int]
    ) -> None:
        writing.set()
        release.wait(5)
        written.append(dict(fields))

    with mock.patch.object(collect, "write_counts", stuck_write):
        flush = threading.Thread(target=flusher.flush)
        flush.start()
        assert writing.wait(5)
        started = time.monotonic()
        flusher.add(BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:2"): 1})), CONFIG)
        assert time.monotonic() - started < 1
        release.set()
        flush.join(5)
        assert flusher.flush()

    assert written == [{(STRIPE_KEY, "1:12:ok:1"): 1}, {(STRIPE_KEY, "1:12:ok:2"): 1}]


def test_add_restarts_a_dead_flush_thread() -> None:
    flusher = CountFlusher()
    flusher.add(BatchCounts(), CONFIG)
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    flusher._thread = dead

    flusher.add(BatchCounts(), CONFIG)
    thread = flusher._thread
    assert thread is not dead and thread.is_alive()
    flusher.stop()


def test_reset_gives_a_forked_child_a_fresh_flusher() -> None:
    flusher = CountFlusher()
    flusher.add(BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:1"): 1})), CONFIG)
    parent_stop, parent_thread = flusher._stop, flusher._thread
    # As if the parent's flush thread held the lock when the process forked.
    flusher._lock.acquire()

    flusher._reset()
    flusher.add(BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:2"): 1})), CONFIG)
    try:
        assert flusher._thread is not parent_thread
        assert flusher._thread is not None and flusher._thread.is_alive()
        assert flusher._pending.fields == Counter({(STRIPE_KEY, "1:12:ok:2"): 1})
    finally:
        parent_stop.set()
        flusher.stop()


class CountingFlusher(CountFlusher):
    def __init__(self, fail_first: bool = False) -> None:
        super().__init__()
        self.fail_first = fail_first
        self.attempts = 0

    def flush(self) -> bool:
        self.attempts += 1
        if self.fail_first and self.attempts == 1:
            raise RuntimeError("boom")
        return super().flush()


def test_flush_thread_backs_off_after_a_failed_flush() -> None:
    flusher = CountingFlusher()
    with override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER="missing"):
        flusher.add(
            BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:1"): 1})),
            replace(CONFIG, flush_interval_seconds=0.1),
        )
        try:
            deadline = time.monotonic() + 5
            while flusher.attempts == 0 and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.5)
            assert flusher.attempts == 1
        finally:
            flusher.stop()


def test_flush_thread_survives_an_error() -> None:
    flusher = CountingFlusher(fail_first=True)
    with mock.patch.object(collect, "FLUSH_BACKOFF_SECONDS", 0.1):
        flusher.add(BatchCounts(), replace(CONFIG, flush_interval_seconds=0.1))
        try:
            deadline = time.monotonic() + 5
            while flusher.attempts < 2 and time.monotonic() < deadline:
                time.sleep(0.05)
            assert flusher.attempts >= 2
            assert flusher._thread is not None and flusher._thread.is_alive()
        finally:
            flusher.stop()


def test_flush_thread_writes_and_stops() -> None:
    client = redis.redis_clusters.get("default")
    client.delete(STRIPE_KEY)
    flusher = CountFlusher()
    flusher.add(
        BatchCounts(fields=Counter({(STRIPE_KEY, "1:12:ok:1"): 1})),
        replace(CONFIG, flush_interval_seconds=0.1),
    )
    thread = flusher._thread
    assert thread is not None and thread.daemon

    deadline = time.monotonic() + 5
    while not client.exists(STRIPE_KEY) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert client.hgetall(STRIPE_KEY) == {"1:12:ok:1": "1"}

    flusher.stop()
    assert not thread.is_alive()


def test_count_spans_keeps_counting_after_an_error() -> None:
    flusher = CountFlusher(background=False)
    spans = [OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(_span())) for _ in range(3)]
    with mock.patch.object(
        collect, "count_span", side_effect=[None, ValueError("boom"), None]
    ) as counted:
        count_spans(flusher, CONFIG, spans, NOW)
    assert counted.call_count == 3


class RecordingBuffer(SpansBuffer):
    def __init__(self) -> None:
        super().__init__(assigned_shards=[0])
        self.spans: list[Span] = []

    def process_spans(self, spans: Sequence[Span], now: int) -> None:
        self.spans.extend(spans)


def _batch(*spans: dict[str, object]) -> Message[ValuesBatch[tuple[int, KafkaPayload]]]:
    partition = Partition(Topic("test"), 0)
    values: ValuesBatch[tuple[int, KafkaPayload]] = [
        BrokerValue(
            (int(END), KafkaPayload(None, orjson.dumps(span), [])), partition, i, datetime.now()
        )
        for i, span in enumerate(spans)
    ]
    return Message(Value(values, {partition: len(values)}))


def _recent_end() -> float:
    # Stay clear of a window's edge so the bucket doesn't change mid-test.
    return float(int(time.time()) // 30 * 30 + 5)


def _run_batch(*spans: dict[str, object], **options: object) -> tuple[RecordingBuffer, bool]:
    """Run spans through process_batch and flush the counts. The bool is the flush result."""
    buffer = RecordingBuffer()
    flusher = CountFlusher(background=False)
    with (
        mock.patch.object(factory, "count_flusher", flusher),
        override_options(
            {**DEFAULT_OPTIONS, **COLLECT_OPTIONS, "spans.drop-in-buffer": [], **options}
        ),
    ):
        factory.process_batch(buffer, _batch(*spans))
    return buffer, flusher.flush()


@pytest.mark.parametrize("collect_on", [True, False])
def test_process_batch_counts_calls(collect_on: bool) -> None:
    end = _recent_end()
    buffer, _ = _run_batch(
        _span(end=end),
        _span({"http.response.status_code": 503}, end=end),
        _span({"sentry.op": "db"}, end=end),
        **{"outage_detector.collect": collect_on},
    )
    assert len(buffer.spans) == 3

    bucket = int(end) // 30 * 30
    client = redis.redis_clusters.get("default")
    stored = client.hgetall(f"outage-detector:30:backend:stripe:{bucket}")
    assert stored == ({"1:12:ok:1": "1", "1:12:5xx:1": "1"} if collect_on else {})
    assert client.get(f"outage-detector:30:backend:_volume:{bucket}") == (
        "2" if collect_on else None
    )


@pytest.mark.parametrize("collect_on", [True, False])
def test_process_batch_falls_back_when_our_attributes_are_invalid(
    collect_on: bool, caplog: pytest.LogCaptureFixture
) -> None:
    end = _recent_end()
    buffer, _ = _run_batch(
        _span({"url.full": 1}, end=end), _span(end=end), **{"outage_detector.collect": collect_on}
    )
    assert len(buffer.spans) == 2
    assert ("outage_detector.collect.decode_fallback" in caplog.messages) == collect_on

    bucket = int(end) // 30 * 30
    client = redis.redis_clusters.get("default")
    assert client.get(f"outage-detector:30:backend:_volume:{bucket}") == (
        "1" if collect_on else None
    )


@pytest.mark.parametrize("status_code", [True, False])
def test_process_batch_counts_spans_with_a_bool_status_code(
    status_code: bool, caplog: pytest.LogCaptureFixture
) -> None:
    end = _recent_end()
    buffer, _ = _run_batch(
        _span({"http.response.status_code": status_code}, end=end),
        _span({"http.response.status_code": status_code, "sentry.status_code": 503}, end=end),
    )
    assert len(buffer.spans) == 2
    assert "outage_detector.collect.decode_fallback" not in caplog.messages

    bucket = int(end) // 30 * 30
    stored = redis.redis_clusters.get("default").hgetall(
        f"outage-detector:30:backend:stripe:{bucket}"
    )
    assert stored == {"1:12:no_resp:1": "1", "1:12:5xx:1": "1"}


def test_process_batch_skips_killswitched_spans() -> None:
    end = _recent_end()
    buffer, _ = _run_batch(_span(end=end), **{"spans.drop-in-buffer": [{"org_id": "1"}]})
    assert buffer.spans == []
    bucket = int(end) // 30 * 30
    assert (
        redis.redis_clusters.get("default").exists(f"outage-detector:30:backend:stripe:{bucket}")
        == 0
    )


def test_process_batch_keeps_spans_when_counting_fails() -> None:
    with mock.patch.object(factory, "count_spans", side_effect=RuntimeError("boom")):
        buffer, _ = _run_batch(_span(end=_recent_end()))
    assert len(buffer.spans) == 1


def test_process_batch_keeps_spans_when_redis_is_missing() -> None:
    with override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER="missing"):
        buffer, flushed = _run_batch(_span(end=_recent_end()))
    assert len(buffer.spans) == 1
    assert not flushed
