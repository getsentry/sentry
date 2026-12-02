from __future__ import annotations

import logging

from sentry import features, options
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# Checked in order; the first flag the organization has picks the limit option.
# The plan flags are targeted by plan family in Flagpole, and a higher family also
# reports the lower ones, so the most specific flag has to win.
_LIMIT_TIERS: tuple[tuple[str, str], ...] = (
    ("organizations:more-projects", "projects.max_per_org.extended"),
    ("organizations:projects-limit-enterprise", "projects.max_per_org.enterprise"),
    ("organizations:projects-limit-business", "projects.max_per_org.business"),
    ("organizations:projects-limit-team", "projects.max_per_org.team"),
)
_DEFAULT_LIMIT_OPTION = "projects.max_per_org.default"


def get_max_projects(organization: Organization) -> int:
    """The most active projects the organization may have, or 0 for no limit."""
    for feature_name, option_name in _LIMIT_TIERS:
        if features.has(feature_name, organization):
            return options.get(option_name)
    return options.get(_DEFAULT_LIMIT_OPTION)


def get_project_limit_error(organization: Organization) -> str | None:
    """The error to return when the organization cannot create another project."""
    max_projects = get_max_projects(organization)
    if not max_projects:
        return None

    project_count = Project.objects.filter(
        organization_id=organization.id, status=ObjectStatus.ACTIVE
    ).count()
    if project_count < max_projects:
        return None

    logger.info(
        "projects.limit_hit",
        extra={
            "organization_id": organization.id,
            "project_count": project_count,
            "max_projects": max_projects,
        },
    )
    metrics.incr("projects.limit_hit")
    return f"You may not exceed {max_projects} projects per organization."
