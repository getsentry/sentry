import logging
from typing import override

from sentry.sentry_apps.services.legacy_webhook.service import send_legacy_webhooks_for_invocation
from sentry.services.eventstore.models import GroupEvent
from sentry.workflow_engine.handlers import action_validators
from sentry.workflow_engine.models import Action
from sentry.workflow_engine.registry import action_handler_registry
from sentry.workflow_engine.types import (
    ActionHandler,
    ActionInvocation,
    ConfigTransformer,
)

logger = logging.getLogger(__name__)


@action_handler_registry.register(Action.Type.PLUGIN)
class PluginActionHandler(ActionHandler):
    event_validators = (action_validators.require_issue_group,)
    invocation_validators = (action_validators.require_project_scoped_detector,)
    group = ActionHandler.Group.OTHER

    config_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "description": "The configuration schema for Plugin Actions",
        "type": "object",
        "properties": {
            "target_identifier": {
                "type": ["string", "null"],
            },
            "target_display": {
                "type": ["string", "null"],
            },
            "target_type": {
                "type": ["integer", "null"],
                "enum": [None],
            },
        },
    }
    data_schema = {}

    @staticmethod
    def get_config_transformer() -> ConfigTransformer | None:
        return None

    @staticmethod
    @override
    def execute(invocation: ActionInvocation) -> None:
        if not isinstance(invocation.event_data.event, GroupEvent):
            return

        try:
            send_legacy_webhooks_for_invocation(invocation)
        except Exception:
            logger.exception(
                "plugin_action_handler.new_path_error",
                extra={"invocation": invocation},
            )
