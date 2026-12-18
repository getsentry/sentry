from __future__ import annotations

import re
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
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
    domain = extractor.extract_str(host).registered_domain
    return domain if domain and _DOMAIN.match(domain) else None


def add_domains(cluster: str, domain_orgs: Collection[tuple[str, int]], now: datetime) -> None:
    """Count each domain's orgs for this week and update its rank."""
    if not domain_orgs:
        return
    week = ranking_week(now)
    # Every write sets the same expiry, so the keys go away a fixed time after their week starts.
    expires_at = int(ranking_expires_at(now).timestamp())
    domains = list({domain for domain, _ in domain_orgs})
    client = redis.redis_clusters.get(cluster)
    with client.pipeline(transaction=False) as pipe:
        for domain, org_id in domain_orgs:
            pipe.pfadd(domain_orgs_key(week, domain), org_id)
        for domain in domains:
            pipe.expireat(domain_orgs_key(week, domain), expires_at)
        for domain in domains:
            # rediscluster's pfcount recurses forever, so send the raw command.
            pipe.execute_command("PFCOUNT", domain_orgs_key(week, domain))
        orgs = pipe.execute()[-len(domains) :]

    # Set the score from the HyperLogLog, so a failed write is fixed by the domain's next one.
    with client.pipeline(transaction=False) as pipe:
        pipe.zadd(domains_key(week), dict(zip(domains, orgs)))
        pipe.expireat(domains_key(week), expires_at)
        pipe.execute()
