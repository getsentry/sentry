from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

import sentry_sdk
from django.db.models import Exists, OuterRef
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from snuba_sdk import Request
from snuba_sdk.column import Column
from snuba_sdk.conditions import Condition, Op
from snuba_sdk.entity import Entity
from snuba_sdk.function import Function
from snuba_sdk.query import Limit, Query

from sentry import options
from sentry.issues.grouptype import ReplayRageClickType
from sentry.issues.search import group_types_from
from sentry.models.group import Group, GroupStatus
from sentry.models.project import Project
from sentry.processing_errors.grouptype import LowValueSpanConfigurationType
from sentry.seer.autofix.constants import FixabilityScoreThresholds
from sentry.seer.autofix.utils import is_issue_category_eligible
from sentry.seer.models.run import SeerRunPullRequest
from sentry.snuba.dataset import Dataset
from sentry.snuba.referrer import Referrer
from sentry.tasks.seer.agentic_triage.models import TriageAction, TriageResult
from sentry.tasks.seer.agentic_triage.skip_cache import recently_skipped
from sentry.types.group import PriorityLevel
from sentry.utils.snuba import raw_snql_query

logger = logging.getLogger("sentry.tasks.seer.agentic_triage")

AGENTIC_TRIAGE_ISSUE_FETCH_LIMIT = 100
# Scales the per-project fetch limit instead of using the flat limit above.
AGENTIC_TRIAGE_PER_PROJECT_FETCH_MULTIPLIER = 3
# Skipped issues can't be filtered at query time, so we page past them. At
# defaults (2 runs/day x 10 candidates, skips expire after 7.5d) live skips
# plateau at ~150 (~1.5 pages), so 10 pages leaves ample headroom.
# The per-project path uses a smaller page (~30) but spreads skips across
# projects, so its per-project window stays well clear too.
AGENTIC_TRIAGE_MAX_SEARCH_PAGES = 10
FIXABILITY_SCORE_THRESHOLD = FixabilityScoreThresholds.MEDIUM.value
AGENTIC_TRIAGE_OCCURRENCE_LOOKBACK = timedelta(days=14)


@dataclass
class ScoredCandidate(TriageResult):
    """A candidate issue with raw signals for ranking."""

    fixability: float | None = None
    times_seen: int = 0
    action: TriageAction = TriageAction.AUTOFIX


def fixability_score_strategy(
    projects: Sequence[Project],
    max_candidates: int,
) -> list[ScoredCandidate]:
    """Scores candidates across all projects combined — a busy project can eat
    the whole max_candidates budget. See fixability_score_strategy_per_project."""
    return _fetch_and_score_agentic(projects, max_candidates, AGENTIC_TRIAGE_ISSUE_FETCH_LIMIT)


def fixability_score_strategy_per_project(
    projects: Sequence[Project],
    max_candidates: int,
) -> list[ScoredCandidate]:
    """Like fixability_score_strategy, but scores each project independently so
    no project can crowd out the others' share of max_candidates."""
    fetch_limit = min(
        AGENTIC_TRIAGE_ISSUE_FETCH_LIMIT,
        max_candidates * AGENTIC_TRIAGE_PER_PROJECT_FETCH_MULTIPLIER,
    )
    selected: list[ScoredCandidate] = []
    for project in projects:
        selected.extend(_fetch_and_score_agentic([project], max_candidates, fetch_limit))
    return selected


def agentic_triage_snuba_factors(
    group_ids: Sequence[int],
    project_ids: Sequence[int],
    organization_id: int,
    *,
    referrer: Referrer,
    environments: Sequence[str] | None = None,
    max_lookback: timedelta | None = None,
) -> dict[int, dict[str, float]]:
    """Single Snuba query returning 4 raw factor values per group over the lookback window.

    `environments` limits the events counted to those environments. Empty or None means all.
    `max_lookback` shortens the lookback window if the configured one is longer.
    """
    lookback = options.get("snuba.search.agentic-triage.lookback-seconds")
    if max_lookback is not None:
        lookback = min(lookback, int(max_lookback.total_seconds()))
    now = timezone.now()
    start = now - timedelta(seconds=lookback)

    select: list[Column | Function] = [
        Column("group_id"),
        Function("max", [Column("timestamp")], alias="max_timestamp"),
        # level is a string in Snuba — map to integer so max() is numeric.
        Function(
            "max",
            [
                Function(
                    "multiIf",
                    [
                        Function("equals", [Column("level"), "fatal"]),
                        4,
                        Function("equals", [Column("level"), "error"]),
                        3,
                        Function("equals", [Column("level"), "warning"]),
                        2,
                        Function("equals", [Column("level"), "info"]),
                        1,
                        0,
                    ],
                )
            ],
            alias="max_level",
        ),
        Function("count", [], alias="event_count"),
    ]
    # uniq(user) is expensive — only include if weight is non-zero.
    if options.get("snuba.search.agentic-triage.user-impact-weight"):
        select.append(Function("uniq", [Column("tags[sentry:user]")], alias="unique_users"))

    where = [
        Condition(Column("group_id"), Op.IN, list(group_ids)),
        Condition(Column("project_id"), Op.IN, list(project_ids)),
        Condition(Column("timestamp"), Op.GTE, start),
        Condition(Column("timestamp"), Op.LT, now),
    ]
    if environments:
        where.append(Condition(Column("environment"), Op.IN, list(environments)))

    query = Query(
        match=Entity("events"),
        select=select,
        where=where,
        groupby=[Column("group_id")],
        limit=Limit(len(group_ids)),
    )
    request = Request(
        dataset=Dataset.Events.value,
        app_id="night_shift",
        query=query,
        tenant_ids={"organization_id": organization_id},
    )
    rows = raw_snql_query(request, referrer=referrer.value)["data"]
    result: dict[int, dict[str, float]] = {}
    for row in rows:
        factors = dict(row)
        # Convert timestamp string to epoch float for scoring.
        ts = factors.get("max_timestamp")
        if isinstance(ts, str):
            dt = parse_datetime(ts)
            factors["max_timestamp"] = dt.timestamp() if dt else 0.0
        result[factors.pop("group_id")] = factors

    logger.info(
        "night_shift.agentic_snuba_factors",
        extra={
            "organization_id": organization_id,
            "num_groups_queried": len(group_ids),
            "num_groups_with_data": len(result),
            "lookback_seconds": lookback,
        },
    )
    return result


AGENTIC_TRIAGE_FACTORS = [
    ("max_timestamp", "snuba.search.agentic-triage.recency-weight"),
    ("max_level", "snuba.search.agentic-triage.severity-weight"),
    ("unique_users", "snuba.search.agentic-triage.user-impact-weight"),
    ("event_count", "snuba.search.agentic-triage.event-volume-weight"),
]


def _agentic_triage_score(
    group_ids: Sequence[int],
    snuba_factors: dict[int, dict[str, float]],
) -> dict[int, float]:
    """Min-max normalize Snuba factors and return {group_id: weighted_score}."""
    active = [(k, options.get(opt)) for k, opt in AGENTIC_TRIAGE_FACTORS if options.get(opt)]
    if not active or not group_ids:
        return {gid: 0.0 for gid in group_ids}

    # Build raw arrays in group_ids order.
    raw = {k: [float(snuba_factors.get(gid, {}).get(k, 0)) for gid in group_ids] for k, _ in active}

    # Min-max normalize each factor.
    normed: dict[str, list[float]] = {}
    for k, vals in raw.items():
        mn, mx = min(vals), max(vals)
        rng = mx - mn
        normed[k] = [(v - mn) / rng if rng else 0.0 for v in vals]

    scores = {gid: sum(w * normed[k][i] for k, w in active) for i, gid in enumerate(group_ids)}

    logger.info(
        "night_shift.agentic_triage_score",
        extra={
            "num_candidates": len(group_ids),
            "num_active_factors": len(active),
            "active_factors": [k for k, _ in active],
        },
    )
    return scores


def agentic_triage_sort_by_score(
    groups: Sequence[Group],
    snuba_factors: dict[int, dict[str, float]],
) -> tuple[list[Group], list[Group]]:
    """Split groups into those with Snuba factors, best score first, and those without.

    Only groups that got Snuba results are scored. Non-error types (issue-platform) won't
    have rows in the events entity. They are returned separately, in their given order, so
    they don't distort min-max normalization.
    """
    with_data = [g for g in groups if g.id in snuba_factors]
    without_data = [g for g in groups if g.id not in snuba_factors]
    scores = _agentic_triage_score([g.id for g in with_data], snuba_factors)
    with_data.sort(key=lambda g: scores.get(g.id, 0.0), reverse=True)
    return with_data, without_data


def agentic_triage_rerank_by_fixability(
    with_data: Sequence[Group],
    without_data: Sequence[Group],
    max_candidates: int,
) -> list[Group]:
    """Take the top 2x max_candidates from each pool, re-rank them by fixability, and
    return the best max_candidates.

    Groups scored below the fixability threshold are dropped. Groups with no fixability
    score are kept, after the ones that have one.
    """
    pool_size = max_candidates * 2
    eligible = [
        g
        for g in [*with_data[:pool_size], *without_data[:pool_size]]
        if g.seer_fixability_score is None or g.seer_fixability_score >= FIXABILITY_SCORE_THRESHOLD
    ]
    eligible.sort(
        key=lambda g: (g.seer_fixability_score is not None, g.seer_fixability_score or 0.0),
        reverse=True,
    )
    return eligible[:max_candidates]


def _fetch_and_score_agentic(
    projects: Sequence[Project],
    max_candidates: int,
    fetch_limit: int,
) -> list[ScoredCandidate]:
    """Agentic triage path: Postgres for eligible groups, Snuba for scoring factors,
    min-max normalize, then re-rank by fixability."""

    # Step 1: Get eligible group IDs from Postgres with pagination.
    # Mirrors the search.backend.query filters: unresolved, un-triaged, eligible types.
    eligible_types = group_types_from([]) | {LowValueSpanConfigurationType.type_id}
    # Rage clicks can't be autofixed — filter them out.
    eligible_types.discard(ReplayRageClickType.type_id)
    type_ids = sorted(eligible_types)
    # Exclude groups Seer ran on within the last 30 days (matching the
    # RecentDateCondition used by the recommended path's search filter).
    seer_recency_cutoff = timezone.now() - timedelta(days=30)
    occurrence_cutoff = timezone.now() - AGENTIC_TRIAGE_OCCURRENCE_LOOKBACK
    base_qs = (
        Group.objects.filter(
            project__in=projects,
            status=GroupStatus.UNRESOLVED,
            type__in=type_ids,
            last_seen__gte=occurrence_cutoff,
        )
        .exclude(seer_explorer_autofix_last_triggered__gte=seer_recency_cutoff)
        # Any prior Seer PR blocks triage, regardless of the PR's age or state.
        .filter(
            ~Exists(
                SeerRunPullRequest.objects.filter(
                    seer_run__agent__project_id=OuterRef("project_id"),
                    seer_run__agent__group_id=OuterRef("id"),
                )
            )
        )
        .order_by("-last_seen")
    )

    # Page through to collect enough non-skipped candidates, same pattern as the
    # recommended path. Skip filtering happens in Python so one page may not yield
    # enough usable candidates.
    candidates: list[Group] = []
    offset = 0
    for _page in range(AGENTIC_TRIAGE_MAX_SEARCH_PAGES):
        batch = list(base_qs[offset : offset + fetch_limit])
        if not batch:
            break

        skipped_ids = recently_skipped(g.id for g in batch)
        for group in batch:
            if group.id in skipped_ids:
                continue
            if not is_issue_category_eligible(group):
                continue
            candidates.append(group)

        offset += fetch_limit
        if len(candidates) >= fetch_limit:
            break

    logger.info(
        "night_shift.agentic_search_results",
        extra={
            "organization_id": projects[0].organization_id,
            "num_candidates": len(candidates),
        },
    )

    if not candidates:
        return []

    # Step 2: One Snuba query for all 4 scoring factors on these groups.
    group_ids = [g.id for g in candidates]
    project_ids = [p.id for p in projects]
    factors = agentic_triage_snuba_factors(
        group_ids,
        project_ids,
        projects[0].organization_id,
        referrer=Referrer.SEER_AGENTIC_TRIAGE_FIXABILITY_SCORE_STRATEGY,
    )

    # Step 3: Score the groups that got Snuba results, best first.
    with_data, without_data = agentic_triage_sort_by_score(candidates, factors)

    # Step 4: Re-rank the top of each pool by fixability.
    selected = [
        ScoredCandidate(group=g, fixability=g.seer_fixability_score, times_seen=g.times_seen)
        for g in agentic_triage_rerank_by_fixability(with_data, without_data, max_candidates)
    ]

    logger.info(
        "night_shift.agentic_selected",
        extra={
            "organization_id": projects[0].organization_id,
            "num_selected": len(selected),
            "num_with_snuba_data": len(with_data),
            "num_without_snuba_data": len(without_data),
        },
    )

    for c in selected:
        if c.fixability is not None:
            sentry_sdk.metrics.distribution("night_shift.fixability_score", c.fixability)

    return selected


def priority_label(priority: int | None) -> str | None:
    if priority is None:
        return None
    try:
        return PriorityLevel(priority).name.lower()
    except ValueError:
        return None
