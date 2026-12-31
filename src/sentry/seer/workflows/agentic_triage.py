"""Picks the issues a scheduled investigation should look at."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import timedelta
from typing import TypedDict

from django.db.models import Exists, OuterRef
from django.utils import timezone

from sentry.models.environment import Environment
from sentry.models.group import Group, GroupStatus
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.autofix.utils import (
    get_eligible_group_types,
)
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowRun,
    SeerWorkflowRunSource,
    SeerWorkflowRunStatus,
)
from sentry.snuba.referrer import Referrer
from sentry.tasks.seer.agentic_triage.simple_triage import (
    agentic_triage_rerank_by_fixability,
    agentic_triage_snuba_factors,
    agentic_triage_sort_by_score,
    priority_label,
)

logger = logging.getLogger(__name__)

MAX_LOOKBACK = timedelta(days=14)
ISSUE_FETCH_LIMIT = 100
# How far back a scheduled agentic triage run looks for issues when the automation has no
# earlier successful scheduled run.
AGENTIC_TRIAGE_DEFAULT_LOOKBACK = timedelta(hours=24)
AGENTIC_TRIAGE_LOOKBACK_BUFFER = timedelta(minutes=1)
# The most issues a scheduled agentic triage run sends to Seer.
AGENTIC_TRIAGE_MAX_CANDIDATES = 12


class IssueCandidate(TypedDict):
    group_id: int
    short_id: str | None
    project_id: int
    title: str
    culprit: str | None
    times_seen: int
    first_seen: str  # ISO 8601
    priority: str | None


def fetch_issue_candidates(
    organization: Organization,
    projects: Sequence[Project],
    *,
    environments: Sequence[str] = (),
    lookback: timedelta = MAX_LOOKBACK,
    max_candidates: int = AGENTIC_TRIAGE_MAX_CANDIDATES,
) -> list[IssueCandidate]:
    """
    The issues in `projects` most worth investigating, best first.

    Ranks issues the way agentic triage does, without its history: an issue Seer has already
    worked on, or that agentic triage skipped, can still be picked. `max_candidates` is shared
    by all the projects, so one busy project can use it up.

    `environments` are environment names, as an automation's filters hold them. An empty list
    means all environments. `lookback` is how recently an issue must have been seen.
    """
    if not projects:
        return []
    projects_by_id = {project.id: project for project in projects}

    candidates: list[IssueCandidate] = []
    for group in _fetch_and_score_issues(
        organization,
        projects,
        environments=list(environments),
        lookback=lookback,
        max_candidates=max_candidates,
    ):
        # Reading the short ID needs the project's slug. Reuse the loaded project.
        group.project = projects_by_id[group.project_id]
        short_id = group.qualified_short_id
        if short_id is None:
            logger.warning(
                "issue_candidates.missing_short_id",
                extra={
                    "organization_id": organization.id,
                    "project_id": group.project_id,
                    "group_id": group.id,
                },
            )
        candidates.append(
            IssueCandidate(
                group_id=group.id,
                short_id=short_id,
                project_id=group.project_id,
                title=group.title,
                culprit=group.culprit or None,
                times_seen=group.times_seen,
                first_seen=group.first_seen.isoformat(),
                priority=priority_label(group.priority),
            )
        )
    return candidates


def _fetch_and_score_issues(
    organization: Organization,
    projects: Sequence[Project],
    *,
    environments: Sequence[str],
    lookback: timedelta,
    max_candidates: int,
) -> list[Group]:
    """Postgres for eligible issues, Snuba for scoring factors, then a re-rank by fixability. Branched from night shift `_fetch_and_score_agentic`."""
    now = timezone.now()
    issues = Group.objects.filter(
        project__in=projects,
        status=GroupStatus.UNRESOLVED,
        type__in=sorted(get_eligible_group_types()),
        last_seen__gte=now - lookback,
    )
    if environments:
        environment_ids = list(
            Environment.objects.filter(
                organization_id=organization.id, name__in=environments
            ).values_list("id", flat=True)
        )
        if not environment_ids:
            return []
        issues = issues.filter(
            Exists(
                GroupEnvironment.objects.filter(
                    group_id=OuterRef("id"), environment_id__in=environment_ids
                )
            )
        )
    groups = list(issues.order_by("-last_seen", "-id")[:ISSUE_FETCH_LIMIT])
    if not groups:
        return []

    factors = agentic_triage_snuba_factors(
        [group.id for group in groups],
        [project.id for project in projects],
        organization.id,
        environments=environments,
        # The scoring window is set by an agentic triage option, but never reaches further back than `lookback`.
        max_lookback=lookback,
        referrer=Referrer.SEER_AUTOMATION_AGENTIC_TRIAGE,
    )

    with_data, without_data = agentic_triage_sort_by_score(groups, factors)

    selected = agentic_triage_rerank_by_fixability(with_data, without_data, max_candidates)

    logger.info(
        "issue_candidates.selected",
        extra={
            "organization_id": organization.id,
            "num_fetched": len(groups),
            "num_with_snuba_data": len(with_data),
            "num_selected": len(selected),
        },
    )
    return selected


def last_run_delta(config: SeerWorkflowConfig, run_id: int) -> timedelta:
    """How recently an issue must have been seen for the run to pick it.

    Reaches back to the automation's last successful scheduled run, so each run covers the
    time since the one before it. Never more than the max lookback.
    """
    last_run_at = (
        SeerWorkflowRun.objects.filter(
            organization_id=config.organization_id,
            workflow_config_id=config.id,
            source=SeerWorkflowRunSource.CRON,
            status=SeerWorkflowRunStatus.COMPLETE,
        )
        .exclude(id=run_id)
        .order_by("-date_added", "-id")
        .values_list("date_added", flat=True)
        .first()
    )
    if last_run_at is None:
        return AGENTIC_TRIAGE_DEFAULT_LOOKBACK
    return min(timezone.now() - last_run_at + AGENTIC_TRIAGE_LOOKBACK_BUFFER, MAX_LOOKBACK)
