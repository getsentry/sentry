"""Enforce the caller's permissions and a shared deadline for context reads.

The scope binds the detector's project and environment to the incident windows.
Each read checks the permissions for its data source before running.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from functools import cached_property
from threading import current_thread, main_thread
from types import FrameType

from rest_framework.exceptions import PermissionDenied

from sentry.api.bases.organization import OrganizationPermission
from sentry.auth.access import Access
from sentry.models.environment import Environment
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.taskworker.timeout import timeout_alarm
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# Leave time to start the workflow (60s task) or return results to Seer (30s HTTP timeout).
_TASK_READ_TIMEOUT = 30
_API_READ_TIMEOUT = 20


@dataclass(frozen=True)
class InvestigationScope:
    organization: Organization
    project: Project
    environment: str
    access: Access
    windows: IncidentWindows
    in_worker: bool = False
    _started_at: float = field(default_factory=lambda: time.monotonic(), init=False)

    def __post_init__(self) -> None:
        if (
            self.project.organization_id != self.organization.id
            or not self.access.has_project_access(self.project)
        ):
            raise PermissionDenied

    @cached_property
    def environment_object(self) -> Environment:
        # An unknown environment must never become an unfiltered list of environments.
        return Environment.get_for_organization_id(self.organization.id, self.environment)

    @contextmanager
    def read(self, permission: type[OrganizationPermission]) -> Iterator[None]:
        """Apply the same read scopes as the corresponding Sentry endpoint."""
        if self.access.scopes.isdisjoint(permission.scope_map["GET"]):
            raise PermissionDenied
        budget = _TASK_READ_TIMEOUT if self.in_worker else _API_READ_TIMEOUT
        remaining = self._started_at + budget - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Anomaly context read budget exhausted")
        # Only the task worker's main thread can interrupt an in-flight read.
        alarm = (
            timeout_alarm(remaining, _read_timeout)
            if self.in_worker and current_thread() is main_thread()
            else nullcontext()
        )
        with alarm:
            yield


def _read_timeout(signum: int, frame: FrameType | None) -> None:
    raise TimeoutError("Anomaly context read budget exhausted")


def read_error(part: str, error: Exception) -> str:
    """Log unexpected failures locally and send only the error type to Seer."""
    # An account can start investigations without permission to read every kind of context.
    if not isinstance(error, PermissionDenied):
        logger.warning("seer.anomaly_context.part_failed", extra={"part": part}, exc_info=True)
        metrics.incr("seer.anomaly_context.part_failed", tags={"part": part}, sample_rate=1)
    return type(error).__name__
