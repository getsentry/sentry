from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import batched

from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.outage_detector.windows import WindowCounts, is_failing, votes

# Rates go in one hash per period. An org that stops voting expires with its last hash.
FAILURE_RATES_PERIOD_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class FailureRate:
    """An org's failing votes for a dependency, weighted by age."""

    bucket: int
    weight: float
    failures: float
    first_seen: int

    @property
    def rate(self) -> float:
        return self.failures / self.weight if self.weight else 0.0


def _decay(rate: FailureRate, bucket: int, settings: ClassSettings) -> float:
    age = max(0, bucket - rate.bucket)
    return 0.5 ** (age / (settings.chronic_half_life_hours * 3600))


def add_vote(
    rate: FailureRate | None, bucket: int, failing: bool, settings: ClassSettings
) -> FailureRate:
    if rate is None:
        return FailureRate(bucket, 1.0, float(failing), bucket)
    decay = _decay(rate, bucket, settings)
    return FailureRate(
        bucket, rate.weight * decay + 1, rate.failures * decay + failing, rate.first_seen
    )


def is_chronic(rate: FailureRate | None, bucket: int, settings: ClassSettings) -> bool:
    return (
        rate is not None
        and bucket - rate.first_seen >= settings.chronic_min_history_hours * 3600
        and rate.weight * _decay(rate, bucket, settings) >= settings.chronic_min_windows
        and rate.rate >= settings.chronic_min_rate
    )


def chronic_orgs(
    window: WindowCounts, rates: Mapping[int, FailureRate], settings: ClassSettings
) -> frozenset[int]:
    """The orgs that vote in this window and are chronic."""
    return frozenset(
        org_id
        for org_id, org in window.orgs.items()
        if votes(org, settings) and is_chronic(rates.get(org_id), window.bucket, settings)
    )


def add_votes(
    window: WindowCounts, rates: Mapping[int, FailureRate], settings: ClassSettings
) -> dict[int, FailureRate]:
    return {
        org_id: add_vote(rates.get(org_id), window.bucket, is_failing(org, settings), settings)
        for org_id, org in window.orgs.items()
        if votes(org, settings)
    }


def failure_rates_key(window_seconds: int, client_class: str, dependency: str, bucket: int) -> str:
    """Hash of org ID to `bucket:weight:failures:first_seen`."""
    period = bucket // FAILURE_RATES_PERIOD_SECONDS
    return f"outage-detector-failure-rates:{window_seconds}:{client_class}:{dependency}:{period}"


def _parse(value: str) -> FailureRate:
    bucket, weight, failures, first_seen = value.split(":")
    return FailureRate(int(bucket), float(weight), float(failures), int(first_seen))


def read_failure_rates(
    client: Client,
    window_seconds: int,
    client_class: str,
    bucket: int,
    windows: Mapping[str, WindowCounts],
) -> dict[str, dict[int, FailureRate]]:
    pipeline = client.pipeline(transaction=False)
    for dependency, window in windows.items():
        orgs = [str(org_id) for org_id in window.orgs]
        # An org's last vote can be in the period before this one.
        for period_bucket in (bucket, bucket - FAILURE_RATES_PERIOD_SECONDS):
            key = failure_rates_key(window_seconds, client_class, dependency, period_bucket)
            pipeline.hmget(key, orgs)
    rates: dict[str, dict[int, FailureRate]] = {}
    for (dependency, window), (current, previous) in zip(
        windows.items(), batched(pipeline.execute(), 2)
    ):
        rates[dependency] = {
            org_id: _parse(in_current or in_previous)
            for org_id, in_current, in_previous in zip(window.orgs, current, previous)
            if in_current or in_previous
        }
    return rates


def record_failure_rates(
    client: Client,
    window_seconds: int,
    client_class: str,
    bucket: int,
    rates: Mapping[str, Mapping[int, FailureRate]],
) -> None:
    pipeline = client.pipeline(transaction=False)
    for dependency, org_rates in rates.items():
        if not org_rates:
            continue
        key = failure_rates_key(window_seconds, client_class, dependency, bucket)
        pipeline.hmset(
            key,
            {
                str(org_id): f"{r.bucket}:{r.weight:.4f}:{r.failures:.4f}:{r.first_seen}"
                for org_id, r in org_rates.items()
            },
        )
        # The next period still reads this hash.
        pipeline.expire(key, 2 * FAILURE_RATES_PERIOD_SECONDS)
    pipeline.execute()
