from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, override

from sentry import features, options
from sentry.workflow_engine.models.workflow import Workflow
from sentry.workflow_engine.registry import workflow_settings_registry
from sentry.workflow_engine.types import (
    NO_API_OPERATIONS_AVAILABLE,
    WorkflowSettings,
    WorkflowType,
)

if TYPE_CHECKING:
    from sentry.models.organization import Organization


@workflow_settings_registry.register(WorkflowType.ALERT)
class AlertWorkflowSettings(WorkflowSettings):
    """
    Prior to the `type` field being supported, all workflows were implicitly `alert` workflows

    Because of this, the `api_availability` of alert workflows must not be changed or it will break
    existing callers
    """

    @override
    @classmethod
    def get_creation_limit(cls, organization: Organization) -> int:
        if features.has("organizations:more-workflows", organization):
            return options.get("workflow_engine.max_more_workflows_per_org")

        return options.get("workflow_engine.max_workflows_per_org")


@workflow_settings_registry.register(WorkflowType.INBOX)
class InboxWorkflowSettings(WorkflowSettings):
    api_availability = NO_API_OPERATIONS_AVAILABLE
    DEFAULT_KEY = "inbox_default"

    # Only internal Inbox saves accept the managed default marker.
    config_schema: ClassVar[dict[str, Any]] = Workflow.config_schema.copy()
    config_schema["properties"] = {
        **config_schema["properties"],
        "default_key": {"const": DEFAULT_KEY},
    }


@workflow_settings_registry.register(WorkflowType.SEER_INVESTIGATION)
class SeerInvestigationWorkflowSettings(WorkflowSettings):
    api_availability = NO_API_OPERATIONS_AVAILABLE
