from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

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
    # Failures from spans alone. We use them when a window's errors came long before its spans.
    span_failures: int = 0
    real_failed_spans: int = 0

    @property
    def calls(self) -> int:
        return self.ok_calls + self.failures

    def add(self, other: OrgCounts) -> None:
        self.ok_calls += other.ok_calls
        self.failures += other.failures
        self.real_spans += other.real_spans
        self.real_failures += other.real_failures
        self.span_failures += other.span_failures
        self.real_failed_spans += other.real_failed_spans

    def spans_only(self) -> OrgCounts:
        return OrgCounts(
            ok_calls=self.ok_calls,
            failures=self.span_failures,
            real_spans=self.real_spans,
            real_failures=self.real_failed_spans,
        )


def is_active(org: OrgCounts, settings: ClassSettings) -> bool:
    # Errors aren't sampled, so an org needs a real span to vote.
    return org.calls >= settings.org_min_calls and org.real_spans > 0


def is_failing(org: OrgCounts, settings: ClassSettings) -> bool:
    return (
        is_active(org, settings)
        and org.real_failures >= settings.org_min_real_failures
        and org.failures >= settings.org_min_failed_share * org.calls
    )


@dataclass(frozen=True)
class WindowCounts:
    dependency: str
    bucket: int
    orgs: Mapping[int, OrgCounts]
    # Estimated calls by outcome, for logs.
    outcomes: Mapping[Outcome, int] = field(default_factory=dict)

    def active_orgs(self, settings: ClassSettings) -> int:
        return sum(1 for org in self.orgs.values() if is_active(org, settings))

    def failing_orgs(self, settings: ClassSettings) -> int:
        return sum(1 for org in self.orgs.values() if is_failing(org, settings))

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
