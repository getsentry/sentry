from typing import override

from sentry.notifications.models.notificationaction import ActionTarget
from sentry.notifications.notification_action.utils import execute_via_group_type_registry
from sentry.workflow_engine.handlers import action_validators
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.registry import action_handler_registry
from sentry.workflow_engine.transformers import TargetTypeConfigTransformer
from sentry.workflow_engine.types import (
    ActionHandler,
    ActionInvocation,
    ConfigTransformer,
)


@action_handler_registry.register(Action.Type.SENTRY_APP)
class SentryAppActionHandler(ActionHandler):
    event_validators = (action_validators.require_issue_group,)
    invocation_validators = (action_validators.require_project_scoped_detector,)
    group = ActionHandler.Group.OTHER

    config_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "description": "The configuration schema for a Sentry App Action",
        "type": "object",
        "properties": {
            "target_identifier": {"type": ["string"], "pattern": "^[0-9]+$"},
            "target_display": {"type": ["string", "null"]},
            "target_type": {
                "type": ["integer"],
                "enum": [ActionTarget.SENTRY_APP.value],
            },
        },
        "required": ["target_type", "target_identifier"],
        "additionalProperties": False,
    }

    data_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "description": "The data schema for a Sentry App Action",
        "type": "object",
        "properties": {
            "settings": {"type": "array"},
        },
        "additionalProperties": False,
    }

    @staticmethod
    def get_config_transformer() -> ConfigTransformer | None:
        return TargetTypeConfigTransformer.from_config_schema(SentryAppActionHandler.config_schema)

    @staticmethod
    @override
    def execute(invocation: ActionInvocation) -> None:
        execute_via_group_type_registry(invocation)
