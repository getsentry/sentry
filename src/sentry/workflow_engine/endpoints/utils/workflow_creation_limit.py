from __future__ import annotations

from typing import TYPE_CHECKING

from sentry.workflow_engine.registry import workflow_settings_registry
from sentry.workflow_engine.types import (
    NoWorkflowCreationLimit,
    WorkflowCreationLimit,
    WorkflowCreationLimitResolver,
)

if TYPE_CHECKING:
    from sentry.models.organization import Organization


def get_workflow_creation_limit(
    workflow_type: str, organization: Organization
) -> WorkflowCreationLimit:
    workflow_settings = workflow_settings_registry.get(workflow_type)

    creation_limit = workflow_settings.creation_limit

    return resolve_workflow_creation_limit(creation_limit, organization)


def resolve_workflow_creation_limit(
    creation_limit: WorkflowCreationLimit | WorkflowCreationLimitResolver,
    organization: Organization,
) -> WorkflowCreationLimit:
    if isinstance(creation_limit, (int, NoWorkflowCreationLimit)):
        return creation_limit

    return creation_limit(organization)
