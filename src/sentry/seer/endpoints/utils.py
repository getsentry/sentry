from __future__ import annotations

import uuid as uuid_module
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, TypeVar

import sentry_sdk
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.authentication import (
    AgentTokenAuthentication,
    ServiceAccountTokenAuthentication,
    UserAuthTokenAuthentication,
)
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.exceptions import UserRequired
from sentry.issues.action_log.request import resolve_action_source
from sentry.issues.action_log.types import ActionSource
from sentry.seer.autofix.constants import AUTOFIX_RUN_SCOPES, PUBLISH_SCOPES
from sentry.seer.credits import SeerCreditDenialReason
from sentry.seer.models.run import SeerAgentRun, SeerRun, SeerRunMirrorStatus
from sentry.utils.numbers import validate_bigint
from sentry.viewer_context import get_viewer_context

if TYPE_CHECKING:
    from sentry.auth.access import Access
    from sentry.models.organization import Organization


SEER_PERMISSION_DENIED = "You are not authorized to perform this action"

# Let API clients like the CLI and MCP tell billing 402s apart without parsing detail text.
# The API schema documents these codes as an enum, so a new code has to be added here.
SeerPaymentRequiredCode = Literal["seer_out_of_credits", "seer_out_of_quota"]
SEER_OUT_OF_CREDITS_CODE: Final[SeerPaymentRequiredCode] = "seer_out_of_credits"
SEER_OUT_OF_QUOTA_CODE: Final[SeerPaymentRequiredCode] = "seer_out_of_quota"

SEER_AUTOFIX_START_OUT_OF_CREDITS_DETAIL = (
    "Your organization does not have enough credit to start an Autofix run."
)
SEER_AUTOFIX_CONTINUE_OUT_OF_CREDITS_DETAIL = (
    "Your organization does not have enough credit to continue your Autofix run."
)
SEER_AGENT_CHAT_OUT_OF_CREDITS_DETAIL = (
    "Your organization does not have enough credit left for you to message Seer."
)
LEGACY_RUN_READ_ONLY_CODE = "legacy_run_read_only"
LEGACY_RUN_READ_ONLY_DETAIL = "This run can no longer be continued. Start a new run."


def record_manual_continuation(request: Request, *, run_id: int) -> None:
    """Identify UI-continued runs for later lookup in proxy cost metrics."""
    if resolve_action_source(request) != ActionSource.WEB:
        return
    viewer = get_viewer_context()
    if viewer is None or viewer.organization_id is None:
        return
    sentry_sdk.metrics.count(
        "seer.run.manual_continuation",
        1,
        attributes={"org_id": str(viewer.organization_id), "run_id": str(run_id)},
    )


def refuse_service_account_token(request: Request) -> None:
    """
    Raise ``UserRequired`` for a request authenticated with a service account token.

    A run started here hands Seer a viewer context that names the service account, not
    the token, so Seer's callbacks would get the account's full scopes. Service-account
    viewer contexts, which Seer itself uses, are still allowed.
    """
    if isinstance(request.successful_authenticator, ServiceAccountTokenAuthentication):
        raise UserRequired()


def refuse_user_token(request: Request) -> None:
    """
    Raise ``UserRequired`` for a request authenticated with a personal API token.

    Mirrors ``refuse_service_account_token``: refuses a personal API token on these
    run-starting POSTs. A browser session is still accepted.
    """
    if isinstance(request.successful_authenticator, UserAuthTokenAuthentication):
        raise UserRequired()


def refuse_agent_token(request: Request) -> None:
    """
    Raise ``UserRequired`` for a request authenticated with a Seer agent token.

    Mirrors ``refuse_user_token``: these run-starting POSTs refuse a Seer agent token.
    A browser session is still accepted.
    """
    if isinstance(request.successful_authenticator, AgentTokenAuthentication):
        raise UserRequired()


def seer_out_of_credits_response(
    detail: str, denial_reason: SeerCreditDenialReason | None
) -> Response:
    return Response(
        {"detail": detail, "code": SEER_OUT_OF_CREDITS_CODE, "denialReason": denial_reason},
        status=status.HTTP_402_PAYMENT_REQUIRED,
    )


def legacy_run_read_only_response() -> Response:
    return Response(
        {"detail": LEGACY_RUN_READ_ONLY_DETAIL, "code": LEGACY_RUN_READ_ONLY_CODE},
        status=status.HTTP_409_CONFLICT,
    )


class OrganizationTraceExplorerAIPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:read"],
        "POST": ["org:read"],
    }


class ResolvedSeerRun(NamedTuple):
    seer_run_state_id: int
    # None for legacy runs created before SeerRun mirroring, which have no row.
    uuid: str | None
    owner_only: bool
    # The feature that started the run, as SeerAgentRun.source. None without that row.
    source: str | None = None


def get_seer_run(seer_run_state_id: int, organization: Organization) -> SeerRun | None:
    """Return the SeerRun mirror row for ``seer_run_state_id`` within this org,
    or None when no row exists (legacy runs predating SeerRun mirroring)."""
    return SeerRun.objects.filter(
        seer_run_state_id=seer_run_state_id, organization=organization
    ).first()  # noqa: S035


_NO_ACCESS_DETAIL = "You do not have access to this run."


def _no_access_response() -> Response:
    return Response(
        {"detail": _NO_ACCESS_DETAIL},
        status=status.HTTP_403_FORBIDDEN,
    )


def _agent_source(run: SeerRun | None) -> str | None:
    agent: SeerAgentRun | None = getattr(run, "agent", None)
    return agent.source if agent is not None else None


def _is_owner_only(run: SeerRun) -> bool:
    """Whether only the owner can act: the run has an owner and no existing issue."""
    agent: SeerAgentRun | None = getattr(run, "agent", None)
    return run.user_id is not None and (agent is None or agent.group is None)


def _can_act_on_run(
    run: SeerRun, user_id: int | None, access: Access | None, publish: bool
) -> bool:
    """Owners can always act; teammates with Seer scope can act on issue and automated runs."""
    if user_id is not None and run.user_id == user_id:
        return True
    if access is None or _is_owner_only(run):
        return False

    scopes = PUBLISH_SCOPES if publish else AUTOFIX_RUN_SCOPES
    agent: SeerAgentRun | None = getattr(run, "agent", None)
    if agent is not None and agent.group_id is not None:
        project = agent.group.project if agent.group else None
    elif agent is not None and agent.project_id is not None:
        project = agent.project
    else:
        return any(access.has_scope(scope) for scope in scopes)
    return project is not None and access.has_any_project_scope(project, scopes)


def resolve_seer_run(
    run_id: str | int,
    organization: Organization,
    *,
    for_continue: bool = False,
    user_id: int | None = None,
    access: Access | None = None,
    publish: bool = False,
) -> ResolvedSeerRun | Response:
    """Resolve a client-facing run id (numeric ``seer_run_state_id`` or
    ``SeerRun.uuid``) to a :class:`ResolvedSeerRun`, or an error ``Response``
    (narrow with ``isinstance``). ``user_id`` alone limits the run to its owner;
    adding ``access`` applies the team rule in :func:`_can_act_on_run`, and
    ``publish`` requires publish scopes. A numeric id with no ``SeerRun`` row is
    rejected in either case. For a not-ready run, a poll gets the 200
    ``{"session": {"status": ...}}`` shape; ``for_continue`` instead gets 409
    (still mirroring) or 422 (mirror failed).
    """
    checked = user_id is not None or access is not None
    runs = SeerRun.objects.filter(organization=organization).select_related(
        "agent__group__project", "agent__project"
    )
    try:
        seer_run_state_id = int(run_id)
    except (TypeError, ValueError):
        seer_run_state_id = None

    if seer_run_state_id is not None:
        if not validate_bigint(seer_run_state_id):
            return Response({"detail": "Invalid run_id"}, status=status.HTTP_400_BAD_REQUEST)
        run = runs.filter(seer_run_state_id=seer_run_state_id).first()  # noqa: S035
        if checked and (run is None or not _can_act_on_run(run, user_id, access, publish)):
            return _no_access_response()
        return ResolvedSeerRun(
            seer_run_state_id,
            str(run.uuid) if run else None,
            owner_only=run is None or _is_owner_only(run),
            source=_agent_source(run),
        )

    try:
        run_uuid = uuid_module.UUID(str(run_id))
    except (TypeError, ValueError):
        return Response({"detail": "Invalid run_id"}, status=status.HTTP_400_BAD_REQUEST)

    run = runs.filter(uuid=run_uuid).first()  # noqa: S035
    if run is None:
        return Response({"session": None}, status=status.HTTP_404_NOT_FOUND)
    if checked and not _can_act_on_run(run, user_id, access, publish):
        return _no_access_response()
    if run.mirror_status == SeerRunMirrorStatus.FAILED:
        if for_continue:
            return Response(
                {"detail": "This run failed to start and cannot be continued."},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        return Response({"session": {"status": "error"}})
    if run.seer_run_state_id is None:
        if for_continue:
            return Response(
                {"detail": "This run is still being created; retry shortly."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response({"session": {"status": "processing"}})
    return ResolvedSeerRun(
        run.seer_run_state_id,
        str(run.uuid),
        owner_only=_is_owner_only(run),
        source=_agent_source(run),
    )


_RpcReturn = TypeVar("_RpcReturn")


def map_org_id_param(func: Callable[..., _RpcReturn]) -> Callable[..., _RpcReturn]:
    """
    Helper to map organization_id parameter to org_id for backwards compatibility.

    Allows RPC methods to use 'organization_id' while underlying functions use 'org_id'.
    The return type is preserved so the seer RPC registries can keep their
    `Callable[..., BaseModel | None]` mypy guard through this wrapper.
    """

    def wrapper(*, organization_id: int, **kwargs: Any) -> _RpcReturn:
        kwargs["org_id"] = organization_id
        return func(**kwargs)

    return wrapper


def accept_organization_id_param(func: Callable[..., _RpcReturn]) -> Callable[..., _RpcReturn]:
    """
    Helper to accept organization_id parameter.

    The return type is preserved so the seer RPC registries can keep their
    `Callable[..., BaseModel | None]` mypy guard through this wrapper.
    """

    def wrapper(*, organization_id: int, **kwargs: Any) -> _RpcReturn:
        return func(**kwargs)

    return wrapper
