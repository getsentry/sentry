"""Picks the issues a scheduled investigation should look at."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.autofix.utils import bulk_read_preferences_from_sentry_db
from sentry.tasks.seer.agentic_triage.simple_triage import (
    fixability_score_strategy,
    priority_label,
)

DEFAULT_MAX_CANDIDATES = 10


class IssueCandidate(TypedDict):
    group_id: int
    short_id: str
    project_id: int
    title: str
    culprit: str | None
    times_seen: int
    first_seen: str  # ISO 8601
    priority: str | None
    # "owner/name" of each repo connected to the issue's project. Never empty.
    connected_repos: list[str]


def select_issue_candidates(
    organization: Organization,
    projects: Sequence[Project],
    *,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
) -> list[IssueCandidate]:
    """
    The issues in `projects` most worth investigating, best first.

    Uses agentic triage's issue filters and ranking. Projects without a connected repo are
    left out. `max_candidates` is shared by all the projects, so one busy project can use it up.
    """
    repos_by_project_id = _connected_repos(organization, projects)
    eligible_projects = {
        project.id: project for project in projects if repos_by_project_id.get(project.id)
    }
    if not eligible_projects:
        return []

    candidates: list[IssueCandidate] = []
    for scored in fixability_score_strategy(list(eligible_projects.values()), max_candidates):
        group = scored.group
        # Reading the short ID needs the project's slug. Reuse the loaded project.
        group.project = eligible_projects[group.project_id]
        short_id = group.qualified_short_id
        if short_id is None:
            continue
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
                connected_repos=repos_by_project_id[group.project_id],
            )
        )
    return candidates


def _connected_repos(
    organization: Organization, projects: Sequence[Project]
) -> dict[int, list[str]]:
    preferences = bulk_read_preferences_from_sentry_db(
        organization.id, [project.id for project in projects], limit_repos=True
    )
    return {
        project_id: [f"{repo.owner}/{repo.name}" for repo in preference.repositories]
        for project_id, preference in preferences.items()
    }
