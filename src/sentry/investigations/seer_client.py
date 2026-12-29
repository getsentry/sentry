from __future__ import annotations

import logging
from typing import Any, Literal

from sentry.hybridcloud.rpc.service import RpcException
from sentry.investigations.contracts import RerunSkipReason
from sentry.models.organization import Organization
from sentry.seer.agent.monitoring_providers import get_monitoring_provider_connections
from sentry.seer.models import SeerApiError
from sentry.viewer_context import ActorId, ActorType

logger = logging.getLogger(__name__)

# Why Seer turned down a command.
CommandRejectionCode = Literal[
    "workflow_version_conflict",
    "idempotency_conflict",
    "invalid_command_target",
    "action_requests_report_changed",
    RerunSkipReason,
    "provider_already_used",
]

__all__ = ["CommandRejectionCode", "monitoring_providers"]


def monitoring_providers(
    organization: Organization, *, actor: ActorId | None, skip_rpc_errors: bool = False
) -> list[dict[str, Any]]:
    """Replace Seer's connections with this actor's personal and organization connections."""

    user_id = actor.id if actor is not None and actor.type == ActorType.USER else None
    try:
        connections = get_monitoring_provider_connections(
            organization, user_id, skip_rpc_errors=skip_rpc_errors
        )
    except RpcException as error:
        logger.warning(
            "investigations.seer_client.monitoring_providers_failed",
            extra={"organization_id": organization.id},
            exc_info=True,
        )
        raise SeerApiError("Failed to load monitoring provider connections", 503) from error
    return [connection.dict() for connection in connections]
