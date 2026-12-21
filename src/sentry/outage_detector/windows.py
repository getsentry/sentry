from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import batched

from sentry.outage_detector.keys import bucket_key, parse_count_field
from sentry.outage_detector.outcomes import Outcome
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client


@dataclass
class OrgCounts:
    """One org's calls to a dependency in one window, with all its projects added up."""

    # Estimated calls, from spans weighted by sample rate. For failures, take failed calls or error
    # events, whichever a project has more of, so a call that sent both only counts once.
    ok_calls: int = 0
    failures: int = 0
    # Unweighted spans, and failures counted the same way from unweighted spans and errors.
    real_spans: int = 0
    real_failures: int = 0
    # The org's average estimated calls per window in the last few minutes, or None with no history.
    recent_call_rate: float | None = None
    # Failures from spans alone. We use them when a window's errors came long before its spans.
    span_failures: int = 0
    real_failed_spans: int = 0
    # A retry of this window already added it to the recent call rate.
    rate_recorded: bool = False

    @property
    def calls(self) -> int:
        return self.ok_calls + self.failures

    def add(self, other: OrgCounts) -> None:
        self.ok_calls += other.ok_calls
        self.failures += other.failures
        self.real_spans += other.real_spans
        self.real_failures += other.real_failures
        if other.recent_call_rate is not None:
            self.recent_call_rate = (self.recent_call_rate or 0) + other.recent_call_rate
        self.span_failures += other.span_failures
        self.real_failed_spans += other.real_failed_spans

    def spans_only(self) -> OrgCounts:
        return OrgCounts(
            ok_calls=self.ok_calls,
            failures=self.span_failures,
            real_spans=self.real_spans,
            real_failures=self.real_failed_spans,
            recent_call_rate=self.recent_call_rate,
        )


def is_active(org: OrgCounts, settings: ClassSettings) -> bool:
    recent = org.recent_call_rate or 0
    # Errors aren't sampled, so an org with no spans votes against its recent call rate. One span
    # from an org that rarely calls says too little.
    if org.real_spans <= 1 and recent < settings.org_min_recent_call_rate:
        return False
    return org.real_spans == 0 or org.calls >= settings.org_min_calls


def votes(org: OrgCounts, settings: ClassSettings) -> bool:
    """Errors only show failures, so an org with no spans votes only when it's failing."""
    return is_active(org, settings) and (org.real_spans > 0 or is_failing(org, settings))


def is_failing(org: OrgCounts, settings: ClassSettings) -> bool:
    calls = org.calls if org.real_spans else max(org.calls, org.recent_call_rate or 0)
    return (
        is_active(org, settings)
        and org.real_failures >= settings.org_min_real_failures
        and org.failures >= settings.org_min_failed_share * calls
    )


class VoteKind(StrEnum):
    """Why an org votes in a window or doesn't. Only the first three vote."""

    SPANS = "spans"
    ONE_SPAN = "one_span"
    ERRORS_FAILING = "errors_failing"
    ERRORS_QUIET = "errors_quiet"
    NO_RATE = "no_rate"
    TOO_FEW_CALLS = "too_few_calls"


def vote_kind(org: OrgCounts, settings: ClassSettings) -> VoteKind:
    if org.real_spans <= 1 and (org.recent_call_rate or 0) < settings.org_min_recent_call_rate:
        return VoteKind.NO_RATE
    if org.real_spans == 0:
        return VoteKind.ERRORS_FAILING if is_failing(org, settings) else VoteKind.ERRORS_QUIET
    if org.calls < settings.org_min_calls:
        return VoteKind.TOO_FEW_CALLS
    return VoteKind.ONE_SPAN if org.real_spans == 1 else VoteKind.SPANS


@dataclass(frozen=True)
class WindowCounts:
    dependency: str
    bucket: int
    orgs: Mapping[int, OrgCounts]
    # Estimated calls by outcome, for logs.
    outcomes: Mapping[Outcome, int] = field(default_factory=dict)

    def active_orgs(self, settings: ClassSettings, skip: Collection[int] = frozenset()) -> int:
        return sum(
            1 for org_id, org in self.orgs.items() if org_id not in skip and votes(org, settings)
        )

    def failing_orgs(self, settings: ClassSettings, skip: Collection[int] = frozenset()) -> int:
        return sum(
            1
            for org_id, org in self.orgs.items()
            if org_id not in skip and is_failing(org, settings)
        )

    def vote_kinds(self, settings: ClassSettings) -> Counter[VoteKind]:
        return Counter(vote_kind(org, settings) for org in self.orgs.values())

    def spans_only(self) -> WindowCounts:
        """Return the window without error events, dropping orgs that have no spans in it."""
        orgs = {org_id: org.spans_only() for org_id, org in self.orgs.items() if org.real_spans}
        return WindowCounts(self.dependency, self.bucket, orgs, self.outcomes)


@dataclass
class _ProjectCounts:
    ok_calls: int = 0
    failed_calls: int = 0
    real_spans: int = 0
    real_failed_spans: int = 0
    errors: int = 0


def window_from_fields(
    dependency: str,
    bucket: int,
    fields: Mapping[str, str],
    failure_outcomes: frozenset[Outcome],
) -> WindowCounts:
    projects: defaultdict[tuple[int, int], _ProjectCounts] = defaultdict(_ProjectCounts)
    outcomes: Counter[Outcome] = Counter()
    for raw_field, raw_count in fields.items():
        count_field = parse_count_field(raw_field)
        if count_field is None or not raw_count.isdecimal():
            continue
        count = int(raw_count)
        project = projects[(count_field.org_id, count_field.project_id)]
        outcomes[count_field.outcome] += count * count_field.weight
        if count_field.outcome is Outcome.ERROR_EVENT:
            project.errors += count
            continue
        project.real_spans += count
        if count_field.outcome in failure_outcomes:
            project.failed_calls += count * count_field.weight
            project.real_failed_spans += count
        else:
            project.ok_calls += count * count_field.weight

    orgs: dict[int, OrgCounts] = {}
    for (org_id, _), project in projects.items():
        orgs.setdefault(org_id, OrgCounts()).add(
            OrgCounts(
                ok_calls=project.ok_calls,
                failures=max(project.failed_calls, project.errors),
                real_spans=project.real_spans,
                real_failures=max(project.real_failed_spans, project.errors),
                span_failures=project.failed_calls,
                real_failed_spans=project.real_failed_spans,
            )
        )
    return WindowCounts(dependency, bucket, orgs, dict(outcomes))


def merge_windows(dependency: str, windows: Iterable[WindowCounts]) -> WindowCounts:
    orgs: dict[int, OrgCounts] = {}
    outcomes: Counter[Outcome] = Counter()
    bucket = 0
    for window in windows:
        bucket = window.bucket
        outcomes.update(window.outcomes)
        for org_id, counts in window.orgs.items():
            orgs.setdefault(org_id, OrgCounts()).add(counts)
    return WindowCounts(dependency, bucket, orgs, dict(outcomes))


def rollup_parents(dependency: str) -> tuple[str, ...]:
    """Cloud leaves roll up by service (`aws/s3`) and by region (`aws/*/us-east-1`)."""
    parts = dependency.split("/")
    if len(parts) != 3:
        return ()
    cloud, service, region = parts
    if region == "other":
        return (f"{cloud}/{service}",)
    return (f"{cloud}/{service}", f"{cloud}/*/{region}")


def with_rollups(leaves: Mapping[str, WindowCounts]) -> dict[str, WindowCounts]:
    children: dict[str, list[WindowCounts]] = {}
    for dependency, window in leaves.items():
        for parent in rollup_parents(dependency):
            children.setdefault(parent, []).append(window)
    parents = {parent: merge_windows(parent, windows) for parent, windows in children.items()}
    return {**leaves, **parents}


def read_windows(
    client: Client,
    window_seconds: int,
    client_class: str,
    dependencies: Iterable[str],
    bucket: int,
    failure_outcomes: frozenset[Outcome],
) -> dict[str, WindowCounts]:
    """Read a window's counts for each dependency that got any calls in it."""
    names = sorted(dependencies)
    pipeline = client.pipeline(transaction=False)
    for dependency in names:
        pipeline.hgetall(bucket_key(window_seconds, client_class, dependency, bucket))
    windows = (
        window_from_fields(dependency, bucket, fields, failure_outcomes)
        for dependency, fields in zip(names, pipeline.execute())
    )
    return {window.dependency: window for window in windows if window.orgs}


def org_rates_key(window_seconds: int, client_class: str, dependency: str, bucket: int) -> str:
    """Hash of org ID to `bucket:recent_call_rate:recent_call_rate_before` at its last window."""
    period = bucket // ORG_RATES_PERIOD_SECONDS
    return f"outage-detector-org-rates:{window_seconds}:{client_class}:{dependency}:{period}"


# Rates go in one hash per period. An org that stops calling expires with its last hash.
ORG_RATES_PERIOD_SECONDS = 2 * 60 * 60
# Below this, an org with no spans in the window has no recent call rate.
_FORGET_BELOW = 0.1


def read_recent_call_rates(
    client: Client,
    window_seconds: int,
    client_class: str,
    leaves: Mapping[str, WindowCounts],
    weight: float,
) -> None:
    """Fill in the recent call rate of each org in these windows."""
    pipeline = client.pipeline(transaction=False)
    for dependency, window in leaves.items():
        orgs = [str(o) for o in window.orgs]
        # An org's last window can be in the period before this one.
        for bucket in (window.bucket, window.bucket - ORG_RATES_PERIOD_SECONDS):
            pipeline.hmget(org_rates_key(window_seconds, client_class, dependency, bucket), orgs)
    for window, (current, previous) in zip(leaves.values(), batched(pipeline.execute(), 2)):
        for org, in_current, in_previous in zip(window.orgs.values(), current, previous):
            value = in_current or in_previous
            if value is None:
                continue
            last, _, rest = value.partition(":")
            rate, _, before = rest.partition(":")
            if int(last) >= window.bucket:
                # A retry gets the same rate as the first try, so its votes don't change.
                org.recent_call_rate = float(before) if before else None
                org.rate_recorded = True
                continue
            # Windows without spans since then count as no calls.
            missed = max(0, (window.bucket - int(last)) // window_seconds - 1)
            # Saved rates have 3 decimal places. Round here so a retry reads the same rate.
            recent = round(float(rate) * (1 - weight) ** missed, 3)
            if recent >= _FORGET_BELOW or org.real_spans:
                org.recent_call_rate = recent


def record_recent_call_rates(
    client: Client,
    window_seconds: int,
    client_class: str,
    leaves: Mapping[str, WindowCounts],
    weight: float,
) -> None:
    """Add this window's calls to the recent call rate of each org that sent spans in it.

    An org that sent only errors keeps its rate, since its calls failed rather than stopped.
    An org that stops calling isn't written to later hashes, so it expires with its last one.
    """
    pipeline = client.pipeline(transaction=False)
    for dependency, window in leaves.items():
        rates: dict[str | bytes, str] = {}
        for org_id, org in window.orgs.items():
            if org.rate_recorded:
                continue
            before = "" if org.recent_call_rate is None else f"{org.recent_call_rate:.3f}"
            if org.real_spans:
                recent = weight * org.calls + (1 - weight) * (org.recent_call_rate or 0)
                rates[str(org_id)] = f"{window.bucket}:{recent:.3f}:{before}"
            elif org.recent_call_rate is not None:
                rates[str(org_id)] = f"{window.bucket}:{before}:{before}"
        if rates:
            key = org_rates_key(window_seconds, client_class, dependency, window.bucket)
            pipeline.hmset(key, rates)
            # The next period still reads this hash.
            pipeline.expire(key, 2 * ORG_RATES_PERIOD_SECONDS)
    pipeline.execute()
