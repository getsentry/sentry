from __future__ import annotations

from typing import TYPE_CHECKING

from sentry.workflow_engine.endpoints.utils.api_availability import get_excluded_types
from sentry.workflow_engine.registry import workflow_settings_registry
from sentry.workflow_engine.types import BaseWorkflowEngineSettings, WorkflowEngineAPIOperation

if TYPE_CHECKING:
    from sentry.auth.principal import RequestPrincipal
    from sentry.models.organization import Organization


def get_excluded_workflow_types(
    operation: WorkflowEngineAPIOperation | str | None,
    organization: Organization,
    *,
    actor: RequestPrincipal | None = None,
) -> list[str]:
    return get_excluded_types(
        workflow_settings_registry.registrations, operation, organization, actor=actor
    )


def get_queryable_workflow_types() -> list[str]:
    """Types the workflow list accepts as a `type` filter for at least some organizations."""

    return [
        workflow_type
        for workflow_type, settings in workflow_settings_registry.registrations.items()
        if settings.api_availability.get(
            WorkflowEngineAPIOperation.LIST,
            BaseWorkflowEngineSettings.DEFAULT_API_AVAILABILITY[WorkflowEngineAPIOperation.LIST],
        )
        is not False
    ]
