"""Limit the context to what the caller can read."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cached_property
from typing import Annotated, Literal, TypedDict

from rest_framework.exceptions import PermissionDenied

from sentry.api.bases.organization import OrganizationPermission
from sentry.apidocs.descriptions import ApiDescription
from sentry.auth.access import Access
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.utils import metrics

logger = logging.getLogger(__name__)


class ReadFailure(TypedDict):
    ok: Literal[False]
    error: Annotated[
        str, ApiDescription("The type of error that stopped this part from being read")
    ]


@dataclass(frozen=True)
class InvestigationScope:
    project: Project
    environment: str
    access: Access
    windows: IncidentWindows

    def __post_init__(self) -> None:
        if not self.access.has_project_access(self.project):
            raise PermissionDenied

    @property
    def organization(self) -> Organization:
        return self.project.organization

    @cached_property
    def environment_object(self) -> Environment:
        # An unknown environment must never become an unfiltered list of environments.
        return Environment.get_for_organization_id(self.organization.id, self.environment)

    def require(self, permission: type[OrganizationPermission]) -> None:
        """Apply the same read scopes as the corresponding Sentry endpoint."""
        if self.access.scopes.isdisjoint(permission.scope_map["GET"]):
            raise PermissionDenied

    def report_failure(self, part: str, error: Exception) -> str:
        """Log why a part is missing. Seer gets the error type, so a gap can't look like a zero."""
        name = type(error).__name__
        metrics.incr(
            "seer.anomaly_context.part_failed", tags={"part": part, "error": name}, sample_rate=1
        )
        # Accounts can start investigations without permission to read every kind of context.
        if not isinstance(error, PermissionDenied):
            logger.error(
                "seer.anomaly_context.part_failed",
                extra={
                    "part": part,
                    "organization_id": self.project.organization_id,
                    "project_id": self.project.id,
                },
                exc_info=error,
            )
        return name
