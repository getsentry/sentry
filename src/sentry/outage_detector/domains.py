from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection
from datetime import UTC, datetime, timedelta

from sentry.uptime.autodetect.url_extraction import extractor
from sentry.utils import redis

# The ranking scores unlisted domains by how many orgs call them, from a sample of calls. We use
# it to grow the allowlist. Each ISO week gets its own ranking so a new vendor doesn't compete
# with old scores.
MAX_RANKED_DOMAINS = 10_000
# Keep last week's ranking readable for about a week after it ends.
RANKING_TTL = timedelta(days=15)
# Senders control the host, so only let plain DNS names become keys.
_DOMAIN = re.compile(r"\A[a-z0-9.-]{1,253}\Z")


def ranking_week(now: datetime) -> str:
    year, week, _ = now.astimezone(UTC).isocalendar()
    return f"{year}-W{week:02d}"


def ranking_expires_at(now: datetime) -> datetime:
    day = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday()) + RANKING_TTL


def domains_key(week: str) -> str:
    return f"outage-detector:domains:{week}"


def domain_orgs_key(week: str, domain: str) -> str:
    return f"outage-detector:domain-orgs:{week}:{domain}"


def registered_domain(host: str) -> str | None:
    """Return the host's registered domain, or None for IPs and internal names."""
    domain = extractor.extract_str(host).registered_domain
    return domain if domain and _DOMAIN.match(domain) else None


def add_domains(cluster: str, domain_orgs: Collection[tuple[str, int]], now: datetime) -> None:
    """Count each domain's orgs for this week and update its rank."""
    week = ranking_week(now)
    # Every write sets the same expiry, so the keys go away a fixed time after their week starts.
    expires_at = int(ranking_expires_at(now).timestamp())
    pairs = list(domain_orgs)
    client = redis.redis_clusters.get(cluster)
    with client.pipeline(transaction=False) as pipe:
        for domain, org_id in pairs:
            pipe.pfadd(domain_orgs_key(week, domain), org_id)
        for domain in {domain for domain, _ in pairs}:
            pipe.expireat(domain_orgs_key(week, domain), expires_at)
        added = pipe.execute()[: len(pairs)]

    # PFADD returns 1 when the org is new to the domain (as far as the HyperLogLog can tell).
    new_orgs = Counter(domain for (domain, _), new in zip(pairs, added) if new)
    if new_orgs:
        with client.pipeline(transaction=False) as pipe:
            for domain, count in new_orgs.items():
                pipe.zincrby(domains_key(week), count, domain)
            pipe.expireat(domains_key(week), expires_at)
            pipe.execute()
