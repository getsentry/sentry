from __future__ import annotations

import logging
from datetime import timedelta

from django.http import HttpRequest
from django.utils import timezone
from rest_framework.request import Request

from sentry.auth.services.auth import AuthenticatedToken
from sentry.issues.action_log.types import (
    SYSTEM_ACTOR,
    ActionSource,
    GroupActionActor,
    GroupActionType,
)
from sentry.issues.models.groupactionlogentry import GroupActionLogEntry
from sentry.middleware import is_frontend_request
from sentry.seer.agent_token import is_agent_auth
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.utils.http import (
    KNOWN_MCP_CLIENT_FAMILIES,
    SEER_REFERRER_HEADER,
    get_mcp_client_family,
    is_mcp_request,
)

logger = logging.getLogger(__name__)


def resolve_action_source(request: Request) -> str:
    """
    Determine the ActionSource from a request. Priority: MCP > Seer > frontend > CLI > API.
    """
    user_agent = request.META.get("HTTP_USER_AGENT", "")

    if is_mcp_request(request):
        family = get_mcp_client_family(request)
        if family in KNOWN_MCP_CLIENT_FAMILIES:
            return f"{ActionSource.MCP}:{family}"
        if family:
            # Values outside this set are logged so we know to add new ones
            logger.warning(
                "group.action_log.unrecognized_mcp_client_family",
                extra={"client_family": family},
            )
        return ActionSource.MCP

    seer_referrer = request.META.get(SEER_REFERRER_HEADER, "")
    if seer_referrer:
        if "slack" in seer_referrer.lower():
            return ActionSource.SEER_SLACK
        return ActionSource.SEER_EXPLORER

    # Seer's agent token and the viewer context it echoes back carry no referrer header.
    # Keep these checks in step with `get_client_kind`.
    if is_agent_auth(getattr(request, "auth", None)) or request.META.get("HTTP_X_VIEWER_CONTEXT"):
        return ActionSource.SEER_EXPLORER

    from sentry.seer.endpoints.seer_rpc import SeerRpcSignatureAuthentication

    if isinstance(
        getattr(request, "successful_authenticator", None), SeerRpcSignatureAuthentication
    ):
        return ActionSource.SEER_EXPLORER

    if is_frontend_request(request):
        return ActionSource.WEB

    if user_agent.startswith("sentry-cli/"):
        return ActionSource.SENTRY_CLI

    return ActionSource.API


def resolve_action_actor(request: Request | HttpRequest) -> GroupActionActor:
    """
    Determine *who* initiated an action from a request, mirroring resolve_action_source (*how*).

    Region-side ``request.auth`` is an ``AuthenticatedToken`` whose ``kind`` distinguishes the
    caller: an org/legacy token is the organization acting, a token tied to an ApiApplication is
    an integration (Sentry App) acting, and everything else authenticated is the user. Falls back
    to SYSTEM_ACTOR when there is no authenticated caller.
    """
    if hasattr(request, "auth"):
        auth = request.auth
        if isinstance(auth, AuthenticatedToken):
            if auth.kind in ("org_auth_token", "api_key"):
                if auth.organization_id is not None:
                    return GroupActionActor.org(auth.organization_id)
            elif auth.kind == "agent_token":
                if auth.user_id is not None:
                    return GroupActionActor.user(auth.user_id)
            elif auth.kind == "api_token":
                user = request.user
                # Gate on is_sentry_app (the app's proxy user), not application_id: an OAuth client
                # acting for a user (e.g. the MCP) also has an application_id but stays USER.
                if (
                    isinstance(user, (User, RpcUser))
                    and user.is_sentry_app
                    and auth.application_id is not None
                ):
                    # Imported here, not at module load, to avoid a circular import.
                    from sentry.sentry_apps.services.app import app_service

                    sentry_app = app_service.get_by_application_id(
                        application_id=auth.application_id
                    )
                    if sentry_app is not None:
                        return GroupActionActor.sentry_app(sentry_app.id)
                if auth.user_id is not None:
                    return GroupActionActor.user(auth.user_id)

    user = request.user
    if isinstance(user, (User, RpcUser)):
        return GroupActionActor.user(user.id)

    return SYSTEM_ACTOR


def has_recent_view(
    group_id: int, *, source: str, actor: GroupActionActor, within: timedelta
) -> bool:
    """
    Whether a ViewAction for this group from *source* and *actor* was logged in the last *within*.

    Only reflects entries already written to the log: views still in the outbox, or published
    while DB writes are disabled for the project, aren't counted.
    """
    return GroupActionLogEntry.objects.filter(
        group_id=group_id,
        date_added__gte=timezone.now() - within,
        type=GroupActionType.VIEW,
        source=source,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
    ).exists()
