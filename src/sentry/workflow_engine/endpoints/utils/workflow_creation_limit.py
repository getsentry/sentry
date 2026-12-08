from __future__ import annotations

from typing import TYPE_CHECKING

from sentry.workflow_engine.registry import workflow_settings_registry
from sentry.workflow_engine.types import WorkflowCreationLimit

if TYPE_CHECKING:
    from sentry.models.organization import Organization


def get_workflow_creation_limit(
    workflow_type: str, organization: Organization
) -> WorkflowCreationLimit:
    workflow_settings = workflow_settings_registry.get(workflow_type)

    return workflow_settings.get_creation_limit(organization)
