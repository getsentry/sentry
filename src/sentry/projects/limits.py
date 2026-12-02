from __future__ import annotations

import logging

from sentry import features, options
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization
from sentry.models.project import Project

logger = logging.getLogger(__name__)


class ProjectLimitExceeded(Exception):
    pass


def get_max_projects(organization: Organization) -> int:
    """The most active projects the organization may have, or 0 for no limit."""
    if features.has("organizations:projects-limit-xlarge", organization):
        return options.get("projects.max_per_org.xlarge")
    if features.has("organizations:projects-limit-large", organization):
        return options.get("projects.max_per_org.large")
    return options.get("projects.max_per_org.default")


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
    return f"You may not exceed {max_projects} projects per organization."
