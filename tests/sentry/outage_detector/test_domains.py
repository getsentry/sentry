import logging
from collections import Counter
from collections.abc import Generator
from dataclasses import replace
from datetime import UTC, datetime

import meteorjson as orjson
import pytest
from django.test import override_settings
from redis.exceptions import ResponseError

from sentry.outage_detector import domain_tasks
from sentry.outage_detector.collect import (
    MAX_PENDING_DOMAIN_ORGS,
    BatchCounts,
    CountFlusher,
    count_spans,
)
from sentry.outage_detector.domain_tasks import (
    MIN_LOGGED_ORGS,
    log_domain_ranking,
    trim_domain_ranking,
)
from sentry.outage_detector.domains import (
    MAX_RANKED_DOMAINS,
    RANKING_TTL,
    add_domains,
    domain_orgs_key,
    domains_key,
    ranking_expires_at,
    ranking_week,
    registered_domain,
)
from sentry.spans.consumers.process.factory import OUTAGE_DETECTOR_SPAN_DECODER
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils import redis
from tests.sentry.outage_detector.test_collect import (
    BACKEND_VOLUME,
    CONFIG,
    NOW,
    STRIPE_KEY,
    _span,
)

SAMPLED = replace(CONFIG, domain_sample_rate=1.0)
TRIM_OPTIONS = {"outage_detector.collect": True}


# Keep each test in one ranking week. The keys expire on Redis's clock, so freeze at the real time.
@pytest.fixture(autouse=True)
def frozen_clock() -> Generator[None]:
    with freeze_time():
        yield


@pytest.mark.parametrize(
    "host,domain",
    [
        ("api.example.com", "example.com"),
        ("tenant.vendor.co.uk", "vendor.co.uk"),
        ("my-app.herokuapp.com", "herokuapp.com"),
        ("sqs.us-east-1.amazonaws.com", "amazonaws.com"),
        ("xn--bcher-kva.example", None),
        ("api.xn--bcher-kva.com", "xn--bcher-kva.com"),
        ("api.bücher.com", "xn--bcher-kva.com"),
        ("api.例え.jp", "xn--r8jz45g.jp"),
        ("bücher.example", None),
        (f"{'ü' * 70}.com", None),
        ("10.0.0.1", None),
        ("localhost", None),
        ("payments.svc.cluster.local", None),
        ("foo{bar}.com", None),
        ("a b.com", None),
        (f"{'a' * 300}.com", None),
    ],
)
def test_registered_domain(host: str, domain: str | None) -> None:
    assert registered_domain(host) == domain


@pytest.mark.parametrize(
    "now,week,expires_at",
    [
        (datetime(2026, 12, 2, 15, tzinfo=UTC), "2026-W49", datetime(2026, 12, 15, tzinfo=UTC)),
        (datetime(2026, 12, 28, tzinfo=UTC), "2026-W53", datetime(2027, 1, 12, tzinfo=UTC)),
        (datetime(2027, 1, 1, 1, tzinfo=UTC), "2026-W53", datetime(2027, 1, 12, tzinfo=UTC)),
    ],
)
def test_ranking_week(now: datetime, week: str, expires_at: datetime) -> None:
    assert ranking_week(now) == week
    assert ranking_expires_at(now) == expires_at


def _week() -> str:
    return ranking_week(datetime.now(UTC))


def _count(flusher: CountFlusher, *calls: tuple[str, int]) -> None:
    spans = [
        OUTAGE_DETECTOR_SPAN_DECODER.decode(orjson.dumps(_span({"url.full": url}, org_id=org_id)))
        for url, org_id in calls
    ]
    count_spans(flusher, SAMPLED, spans, NOW)


@pytest.mark.parametrize("cluster", ["default", "cluster"])
def test_ranks_unlisted_domains_by_orgs(cluster: str) -> None:
    week = _week()
    client = redis.redis_clusters.get(cluster)
    keys = [
        domains_key(week),
        domain_orgs_key(week, "example.com"),
        domain_orgs_key(week, "example.org"),
        STRIPE_KEY,
        BACKEND_VOLUME,
    ]
    for key in keys:
        client.delete(key)

    flusher = CountFlusher(background=False)
    try:
        with override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER=cluster):
            _count(
                flusher,
                ("https://api.example.com/a", 1),
                ("https://cdn.example.com/b", 2),
                ("https://api.example.com/c", 2),
                ("https://other.example.org/", 3),
                ("https://api.stripe.com/v1", 4),
                ("http://10.0.0.1/", 5),
            )
            assert flusher.flush()
            _count(flusher, ("https://api.example.com/", 1), ("https://other.example.org/", 4))
            assert flusher.flush()

        assert client.zrange(domains_key(week), 0, -1, withscores=True) == [
            ("example.com", 2.0),
            ("example.org", 2.0),
        ]
        # rediscluster's pfcount recurses forever, so send the raw command.
        assert client.execute_command("PFCOUNT", domain_orgs_key(week, "example.com")) == 2
        for key in (domains_key(week), domain_orgs_key(week, "example.com")):
            assert 0 < client.ttl(key) <= RANKING_TTL.total_seconds()
        assert client.hgetall(STRIPE_KEY) == {"4:12:ok:1": "1"}
    finally:
        for key in keys:
            client.delete(key)


@pytest.mark.parametrize("cluster", ["default", "cluster"])
def test_failed_score_write_is_fixed_by_next_write(cluster: str) -> None:
    week = _week()
    client = redis.redis_clusters.get(cluster)
    keys = [domains_key(week), domain_orgs_key(week, "example.com")]
    client.delete(*keys)
    try:
        client.set(domains_key(week), "not a sorted set")
        with pytest.raises(ResponseError):
            add_domains(cluster, [("example.com", 1), ("example.com", 2)], datetime.now(UTC))
        client.delete(domains_key(week))

        # Org 1 is already in the HyperLogLog, but the score still catches up.
        add_domains(cluster, [("example.com", 1)], datetime.now(UTC))
        assert client.zscore(domains_key(week), "example.com") == 2
        assert client.execute_command("PFCOUNT", domain_orgs_key(week, "example.com")) == 2
    finally:
        client.delete(*keys)


def test_trimmed_domain_is_readded_with_its_new_count() -> None:
    week = _week()
    key = domains_key(week)
    client = redis.redis_clusters.get("default")
    client.delete(key)
    client.zadd(key, {f"d{i}.example.com": i + 10 for i in range(MAX_RANKED_DOMAINS)})
    add_domains(
        "default", [("trimmed.example.com", org_id) for org_id in range(3)], datetime.now(UTC)
    )
    with override_options(TRIM_OPTIONS):
        trim_domain_ranking()
    assert client.zscore(key, "trimmed.example.com") is None
    assert client.exists(domain_orgs_key(week, "trimmed.example.com")) == 0

    # A writer that raced the trim left its old count behind without a HyperLogLog.
    client.zadd(key, {"trimmed.example.com": 3})
    add_domains("default", [("trimmed.example.com", 7)], datetime.now(UTC))
    assert client.zscore(key, "trimmed.example.com") == 1


def test_unsampled_calls_are_not_ranked() -> None:
    flusher = CountFlusher(background=False)
    count_spans(
        flusher,
        CONFIG,
        [
            OUTAGE_DETECTOR_SPAN_DECODER.decode(
                orjson.dumps(_span({"url.full": "https://example.com/"}))
            )
        ],
        NOW,
    )
    assert flusher.flush()
    assert redis.redis_clusters.get("default").exists(domains_key(_week())) == 0


def test_ranking_error_keeps_counts() -> None:
    client = redis.redis_clusters.get("default")
    client.set(domains_key(_week()), "not a sorted set")
    flusher = CountFlusher(background=False)
    _count(flusher, ("https://api.example.com/", 1), ("https://api.stripe.com/v1", 1))
    assert flusher.flush()
    assert client.hgetall(STRIPE_KEY) == {"1:12:ok:1": "1"}


def test_ranking_pairs_have_their_own_cap() -> None:
    pending = BatchCounts(domain_orgs={(f"d{i}.com", 1) for i in range(MAX_PENDING_DOMAIN_ORGS)})
    pending.merge(
        BatchCounts(fields=Counter({("k", "f"): 1}), domain_orgs={("d0.com", 1), ("new.com", 1)})
    )
    assert ("new.com", 1) not in pending.domain_orgs
    assert pending.domain_dropped == 1
    assert pending.fields == Counter({("k", "f"): 1})
    assert pending.dropped == 0


@pytest.mark.parametrize("cluster", ["default", "cluster"])
def test_trim_keeps_top_domains(cluster: str) -> None:
    week = _week()
    key = domains_key(week)
    client = redis.redis_clusters.get(cluster)
    client.delete(key)
    client.zadd(key, {f"d{i}.example.com": i for i in range(MAX_RANKED_DOMAINS + 1003)})
    for domain in ["d0.example.com", "d1002.example.com", "d1003.example.com"]:
        client.pfadd(domain_orgs_key(week, domain), 1)

    try:
        with (
            override_options(TRIM_OPTIONS),
            override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER=cluster),
        ):
            trim_domain_ranking()

        assert client.zcard(key) == MAX_RANKED_DOMAINS
        assert client.zscore(key, "d1002.example.com") is None
        assert client.zscore(key, "d1003.example.com") == 1003
        assert client.exists(domain_orgs_key(week, "d0.example.com")) == 0
        assert client.exists(domain_orgs_key(week, "d1002.example.com")) == 0
        assert client.exists(domain_orgs_key(week, "d1003.example.com")) == 1
    finally:
        client.delete(key, domain_orgs_key(week, "d1003.example.com"))


def test_trim_leaves_a_small_ranking_alone() -> None:
    client = redis.redis_clusters.get("default")
    key = domains_key(_week())
    client.zadd(key, {"example.com": 5})
    with override_options(TRIM_OPTIONS):
        trim_domain_ranking()
    assert client.zrange(key, 0, -1) == ["example.com"]


def test_trim_does_nothing_when_collect_is_off() -> None:
    client = redis.redis_clusters.get("default")
    key = domains_key(_week())
    client.zadd(key, {f"d{i}.com": i for i in range(MAX_RANKED_DOMAINS + 1)})
    with override_options({**TRIM_OPTIONS, "outage_detector.collect": False}):
        trim_domain_ranking()
    assert client.zcard(key) == MAX_RANKED_DOMAINS + 1


@django_db_all
def test_trim_with_default_options_doesnt_raise() -> None:
    trim_domain_ranking()
    with (
        override_options(TRIM_OPTIONS),
        override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER="missing"),
    ):
        trim_domain_ranking()


def _ranking_logs(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    with caplog.at_level("INFO", logger=domain_tasks.logger.name):
        with override_options(TRIM_OPTIONS):
            log_domain_ranking()
    return [r for r in caplog.records if r.message == "outage_detector.domain_ranking"]


def test_log_lists_top_domains(caplog: pytest.LogCaptureFixture) -> None:
    week = _week()
    client = redis.redis_clusters.get("default")
    orgs = {
        "example.com": MIN_LOGGED_ORGS - 1,
        "example.org": MIN_LOGGED_ORGS + 2,
        "example.net": MIN_LOGGED_ORGS,
    }
    client.delete(domains_key(week), *(domain_orgs_key(week, d) for d in orgs))
    add_domains(
        "default",
        [(domain, org_id) for domain, count in orgs.items() for org_id in range(count)],
        datetime.now(UTC),
    )

    (record,) = _ranking_logs(caplog)
    assert getattr(record, "week") == week
    assert getattr(record, "domains") == [
        ["example.org", MIN_LOGGED_ORGS + 2],
        ["example.net", MIN_LOGGED_ORGS],
    ]


def test_log_skips_an_empty_week(caplog: pytest.LogCaptureFixture) -> None:
    redis.redis_clusters.get("default").delete(domains_key(_week()))
    assert _ranking_logs(caplog) == []
