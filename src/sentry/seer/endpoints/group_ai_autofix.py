from __future__ import annotations

import logging
import uuid
from collections.abc import Collection
from typing import Annotated, Any, Final, Literal, NotRequired, TypedDict

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sentry_protos.billing.v1.common.v1 import seer_billing_feature_pb2 as billing

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.conditional_get import ConditionalGetResponseMixin
from sentry.api.exceptions import InsufficientScope
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.autofix_examples import AutofixExamples
from sentry.apidocs.parameters import GlobalParams, IssueParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.elevated_mode import has_elevated_mode
from sentry.auth.principal import acting_user, acting_user_id
from sentry.issues.action_log import (
    action_context_scope,
)
from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.issues.action_log.types import ActionSource, GroupActorType
from sentry.issues.endpoints.bases.group import GroupAiEndpoint, GroupAiPermission
from sentry.issues.formatting.autofix import format_autofix
from sentry.issues.formatting.mixin import VALID_FORMATS, FormattableResponseMixin
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.ratelimits.config import RateLimitConfig
from sentry.seer.agent.billing import LegacyBillingHint, autofix_legacy_origin
from sentry.seer.autofix.autofix_agent import (
    get_autofix_agent_state,
    get_autofix_run_state,
    trigger_autofix_agent,
    trigger_coding_agent_handoff,
    trigger_push_changes,
)
from sentry.seer.autofix.coding_agent import (
    poll_claude_code_agents,
    poll_github_copilot_agents,
)
from sentry.seer.autofix.commit_author import commit_author_for_user
from sentry.seer.autofix.constants import PUBLISH_SCOPES, AutofixReferrer
from sentry.seer.autofix.exceptions import NoSeerQuotaException, SeerOutOfCreditsException
from sentry.seer.autofix.feature.dispatch import (
    get_run_billing_feature,
    should_use_single_run,
    single_run_stopping_point,
)
from sentry.seer.autofix.feature.models import FEATURE_ID as AUTOFIX_FEATURE_ID
from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.on_completion_hook import get_run_stopping_point
from sentry.seer.autofix.pr_iteration.manual_trigger import handle_ui_feedback
from sentry.seer.autofix.pr_iteration.ui_state import get_pr_iteration_state_fields
from sentry.seer.autofix.prompt_redaction import redact_autofix_prompts
from sentry.seer.autofix.single_run import (
    is_single_run,
    is_single_run_record,
    rename_single_run_root_cause,
)
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.types import (
    AutofixHandoffResponse,
    AutofixPostResponse,
    AutofixStateResponse,
)
from sentry.seer.autofix.utils import (
    AutofixStoppingPoint,
    CodingAgentProviderType,
    has_project_connected_repos,
)
from sentry.seer.credits import SeerCreditDenialReason
from sentry.seer.endpoints.organization_seer_onboarding_check import (
    has_supported_scm_integration,
)
from sentry.seer.endpoints.utils import (
    SEER_AUTOFIX_CONTINUE_OUT_OF_CREDITS_DETAIL,
    SEER_AUTOFIX_START_OUT_OF_CREDITS_DETAIL,
    SEER_OUT_OF_QUOTA_CODE,
    SEER_PERMISSION_DENIED,
    SeerPaymentRequiredCode,
    get_seer_run,
    record_manual_continuation,
    refuse_service_account_token,
    resolve_seer_run,
    seer_out_of_credits_response,
)
from sentry.seer.models import UNKNOWN_RUN_ID_FOR_GROUP, SeerPermissionError
from sentry.types.activity import ActivityType
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import metrics
from sentry.utils.cache import cache
from sentry.utils.http import is_mcp_request

logger = logging.getLogger(__name__)

# Keep in sync with AUTOFIX_USER_CONTEXT_MAX_LENGTH in
# static/app/components/events/autofix/types.ts.
USER_CONTEXT_MAX_LENGTH = 10000

# Marks the one 409 from this endpoint that a caller can recover from on its own:
# the run named in the body is alive, so polling it is the whole remedy.
RunInFlightCode = Literal["run_in_flight"]
RUN_IN_FLIGHT_CODE: Final[RunInFlightCode] = "run_in_flight"
NEW_RUN_IN_FLIGHT_DETAIL = "An autofix run is already running for this issue"

# The API schema documents these codes as an enum, so a new code has to be added here.
AutofixSetupCode = Literal["scm_integration_required", "repos_not_linked"]

AUTOFIX_SETUP_REQUIRED_DETAIL: dict[AutofixSetupCode, str] = {
    "scm_integration_required": (
        "Seer Autofix requires a supported SCM integration (GitHub or GitLab) "
        "to be installed for your organization before a new run can be started."
    ),
    "repos_not_linked": (
        "Seer Autofix requires repositories to be connected to this project "
        "before a new run can be started."
    ),
}

SINGLE_RUN_STEP_DETAIL = (
    "This Autofix run goes from root cause to code changes in one pass, so it can't run "
    "a separate step. Fetch the run for its result, or leave out the run ID to start a new one."
)


class AutofixConflictResponse(TypedDict):
    detail: Annotated[str, ApiDescription("Why the step can't run")]
    code: NotRequired[
        Annotated[
            Literal[AutofixSetupCode, RunInFlightCode],
            ApiDescription(
                "Set when a client can act on the conflict. `scm_integration_required` and "
                "`repos_not_linked` mean the organization or project must finish Seer setup "
                "before a new run can start. `run_in_flight` means a step is already running "
                "for the run in `run_id`, or a new run was refused because one is already "
                "running on this issue, so poll it instead of retrying"
            ),
        ]
    ]
    run_id: NotRequired[
        Annotated[
            int | None,
            ApiDescription(
                "ID of the run in Seer. Set with `run_in_flight`, null when the running run "
                "isn't known yet"
            ),
        ]
    ]
    sentry_run_id: NotRequired[
        Annotated[
            str | None,
            ApiDescription(
                "ID of the run in Sentry. Set with `run_in_flight`, null for legacy runs"
            ),
        ]
    ]


class AutofixPaymentRequiredResponse(TypedDict):
    detail: Annotated[str, ApiDescription("Why the organization can't run Seer")]
    code: Annotated[
        SeerPaymentRequiredCode,
        ApiDescription(
            "`seer_out_of_credits` when the organization does not have enough Seer credits, "
            "`seer_out_of_quota` when it has no Seer budget"
        ),
    ]
    denialReason: NotRequired[
        Annotated[
            SeerCreditDenialReason | None,
            ApiDescription(
                "Set with `seer_out_of_credits`. `not_enough_credits` when the organization's "
                "credit balance doesn't cover the operation, `daily_cap_exceeded` when it would "
                "pass the organization's daily spend cap, null when no reason is known"
            ),
        ]
    ]


class GroupAutofixPermission(GroupAiPermission):
    # `seer:write` covers the analysis steps only; see _require_publish_scope.
    scope_map = {
        **GroupAiPermission.scope_map,
        "POST": ["event:write", "event:admin", "seer:write"],
    }

    def has_permission(self, request: Request, view: APIView) -> bool:
        if request.method == "POST":
            refuse_service_account_token(request)
        return super().has_permission(request, view)


# Steps that still need explicit user approval (`event:write`) because they act outside
# Sentry: pushing a branch, opening or iterating on a pull request, or handing the run to
# an external coding agent.
PUBLISH_STEPS = frozenset({"open_pr", "coding_agent_handoff", "pr_iteration"})


# If an autofix can be handed off we want to use these stopping points to require user approval
HANDOFF_STOPPING_POINTS = frozenset(
    {AutofixStoppingPoint.SOLUTION.value, AutofixStoppingPoint.CODE_CHANGES.value}
)


def _require_publish_scope(
    request: Request, group: Group, step: str, stopping_points: Collection[str | None]
) -> None:
    """`seer:write` lets a caller run Autofix analysis but not publish its result. A
    request still needs `event:write` when it, or the completion hook continuing the run
    toward `stopping_points`, can act outside Sentry: a publishing step, a run headed
    for a pull request, or root cause on a run that may then hand off to a coding agent.
    Raising the RFC 6750 challenge lets the Seer agent ask for approval."""
    may_publish = (
        step in PUBLISH_STEPS
        or AutofixStoppingPoint.OPEN_PR.value in stopping_points
        or (
            step == AutofixStep.ROOT_CAUSE.value
            and not HANDOFF_STOPPING_POINTS.isdisjoint(stopping_points)
        )
    )
    if not may_publish:
        return
    if request.access.has_any_project_scope(group.project, PUBLISH_SCOPES):
        return
    raise InsufficientScope({"event:write"})


def _is_unknown_run_id_error(error: SeerPermissionError) -> bool:
    return getattr(error, "message", None) == UNKNOWN_RUN_ID_FOR_GROUP


def _parse_autofix_referrer(raw: str | None, request: Request) -> AutofixReferrer:
    if raw is None:
        # Fall back to the request origin: requests from the Sentry MCP server are
        # attributed to MCP, everything else to the generic endpoint referrer.
        if is_mcp_request(request):
            return AutofixReferrer.MCP
        return AutofixReferrer.GROUP_AUTOFIX_ENDPOINT
    try:
        return AutofixReferrer(raw)
    except ValueError:
        logger.warning("group_ai_autofix.unknown_referrer", extra={"referrer": raw})
        return AutofixReferrer.UNKNOWN


def _record_user_context_length(request_data: Any) -> None:
    """Record the length of the user context passed to POST, including rejected requests."""
    if not isinstance(request_data, dict):
        return

    user_context = request_data.get("user_context", request_data.get("userContext"))
    if user_context is None:
        return

    metrics.distribution(
        "seer.autofix.user_context.length",
        len(user_context) if isinstance(user_context, str) else 0,
        sample_rate=1.0,  # data should be sparse enough
    )


def _run_in_flight_response(detail: str, run_id: int | None, sentry_run_id: str | None) -> Response:
    return Response(
        {
            "detail": detail,
            "code": RUN_IN_FLIGHT_CODE,
            "run_id": run_id,
            "sentry_run_id": sentry_run_id,
        },
        status=status.HTTP_409_CONFLICT,
    )


def _check_autofix_setup(organization: Organization, project: Project) -> AutofixSetupCode | None:
    """Return the setup code blocking a new autofix run, or None if it can start.

    Mirrors the frontend gate in AutofixContent: legacy usage-based Seer plans
    (organizations:seer-added) may run autofix without an SCM integration or
    linked repos, so the checks are skipped for them.
    """
    if features.has("organizations:seer-added", organization):
        return None

    if not has_supported_scm_integration(organization):
        return "scm_integration_required"

    if not has_project_connected_repos(organization, project):
        return "repos_not_linked"

    return None


class ExplorerAutofixRequestSerializer(CamelSnakeSerializer[dict[str, Any]]):
    """Serializer for the agent-based autofix requests."""

    step = serializers.ChoiceField(
        required=False,
        choices=[
            "root_cause",
            "solution",
            "code_changes",
            "pr_iteration",
            "open_pr",
            "coding_agent_handoff",
        ],
        default="root_cause",
        help_text="Which autofix step to run.",
    )
    stopping_point = serializers.ChoiceField(
        required=False,
        choices=["root_cause", "solution", "code_changes", "open_pr"],
        help_text="Where the issue fix process should stop. If not provided, will run to root cause.",
    )
    run_id = serializers.IntegerField(
        required=False,
        help_text=(
            "**Deprecated** in favor of sentry_run_id; retained for backward "
            "compatibility. The existing run's numeric Seer id to continue. If "
            "neither run_id nor sentry_run_id is provided, starts a new run."
        ),
    )
    sentry_run_id = serializers.UUIDField(
        required=False,
        help_text=(
            "Existing run's UUID to continue. Preferred over run_id, and takes "
            "precedence when both are given."
        ),
    )
    integration_id = serializers.IntegerField(
        required=False,
        help_text="Coding agent integration ID. Required for coding_agent_handoff step (unless provider is specified).",
    )
    provider = serializers.CharField(
        required=False,
        help_text="Coding agent provider (e.g., 'github_copilot'). Alternative to integration_id for user-authenticated providers.",
    )
    user_context = serializers.CharField(
        required=False,
        max_length=USER_CONTEXT_MAX_LENGTH,
        help_text="Optional user context to append to the step prompt.",
        allow_blank=True,
    )
    repo_name = serializers.CharField(
        required=False,
        help_text="Optional repository name for which to create the pull request. Do not pass a repository name to create pull requests in all relevant repositories.",
    )
    insert_index = serializers.IntegerField(
        required=False,
        help_text="Block index to insert at. When provided, truncates blocks after this point for retry-from-step.",
    )
    referrer = serializers.CharField(
        required=False,
        help_text="Referrer identifying where the issue fix was triggered from.",
    )

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        stopping_point = data.get("stopping_point", None)
        # Stopping points take precedence and forces full automation from `root_cause`
        if stopping_point:
            data["step"] = "root_cause"
        return data


@cell_silo_endpoint
@extend_schema(tags=["Seer"])
class GroupAutofixEndpoint(ConditionalGetResponseMixin, FormattableResponseMixin, GroupAiEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    idempotent_methods = frozenset()
    formatter_adapter = staticmethod(format_autofix)
    owner = ApiOwner.ML_AI
    permission_classes = (GroupAutofixPermission,)
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.IP: RateLimit(limit=25, window=60),
                RateLimitCategory.USER: RateLimit(limit=25, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=100, window=60 * 60),  # 1 hour
            },
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=1024, window=60),
                RateLimitCategory.USER: RateLimit(limit=1024, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=8192, window=60),
            },
        }
    )

    @extend_schema(
        operation_id="startOrganizationIssueAutofix",
        summary="Start Seer Issue Fix",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
        ],
        request=ExplorerAutofixRequestSerializer,
        responses={
            202: inline_sentry_response_serializer("AutofixPostResponse", AutofixPostResponse),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            402: inline_sentry_response_serializer(
                "AutofixPaymentRequiredResponse", AutofixPaymentRequiredResponse
            ),
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: inline_sentry_response_serializer(
                "AutofixConflictResponse", AutofixConflictResponse
            ),
        },
        examples=AutofixExamples.AUTOFIX_POST_RESPONSE,
    )
    def post(
        self, request: Request, group: Group
    ) -> (
        Response[AutofixPostResponse]
        | Response[AutofixHandoffResponse]
        | Response[None]
        | Response[DetailResponse]
        | Response[AutofixConflictResponse]
        | Response[AutofixPaymentRequiredResponse]
        | Response[ValidationErrorResponse]
        | Response[str]
    ):
        """
        Trigger a Seer Issue Fix run for a specific issue.

        The issue fix process can:
        - Identify the root cause of the issue
        - Propose a solution
        - Generate code changes
        - Create a pull request with the fix

        The process runs asynchronously, and you can get the state using the GET endpoint.
        """
        _record_user_context_length(request.data)
        serializer = ExplorerAutofixRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        step = data.get("step", "root_cause")
        stopping_point = data.get("stopping_point")
        stopping_points = {stopping_point}
        is_new_run = data.get("sentry_run_id") is None and data.get("run_id") is None
        if (
            stopping_point is None
            and is_new_run
            and should_use_single_run(group, step)
            and single_run_stopping_point(group.project, None) == AutofixStoppingPoint.OPEN_PR
        ):
            stopping_points.add(AutofixStoppingPoint.OPEN_PR.value)
        _require_publish_scope(request, group, step, stopping_points)

        # Prefer sentry_run_id (a uuid.UUID) over numeric run_id; None = new run.
        sentry_run_id_param: uuid.UUID | None = data.get("sentry_run_id")
        legacy_run_id_param = data.get("run_id")
        run_ref: str | int | None = (
            str(sentry_run_id_param) if sentry_run_id_param is not None else legacy_run_id_param
        )

        if sentry_run_id_param is None and legacy_run_id_param is not None:
            logger.info(
                "group_ai_autofix.legacy_integer_run_id",
                extra={
                    "run_id": legacy_run_id_param,
                    "referrer": data.get("referrer"),
                    "is_mcp_request": is_mcp_request(request),
                    "user_agent": request.META.get("HTTP_USER_AGENT", "")[:256],
                    "organization_id": group.organization.id,
                },
            )

        resolved_run_id: int | None = None
        resolved_sentry_run_id: str | None = None
        if run_ref is not None:
            resolved = resolve_seer_run(run_ref, group.organization, for_continue=True)
            if isinstance(resolved, Response):
                return resolved
            resolved_run_id = resolved.seer_run_state_id
            resolved_sentry_run_id = resolved.uuid

        is_autofix_kickoff = resolved_run_id is None
        user_context = data.get("user_context")

        referrer = _parse_autofix_referrer(data.get("referrer"), request)

        run_id: int | None
        sentry_run_id: str | None

        feature_id = AUTOFIX_FEATURE_ID
        match step:
            case "coding_agent_handoff":
                integration_id = data.get("integration_id")
                provider = data.get("provider")

                if resolved_run_id is None or (not integration_id and not provider):
                    return Response(
                        {
                            "detail": "run_id and either integration_id or provider are required for coding_agent_handoff"
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if integration_id and provider:
                    return Response(
                        {"detail": "Cannot specify both integration_id and provider"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                try:
                    handoff_result: AutofixHandoffResponse = trigger_coding_agent_handoff(
                        group=group,
                        run_id=resolved_run_id,
                        referrer=referrer,
                        integration_id=integration_id,
                        provider=provider,
                        user_id=acting_user_id(request.user),
                        auto_create_pr=True,
                    )
                except SeerPermissionError as e:
                    if _is_unknown_run_id_error(e):
                        return Response(status=status.HTTP_404_NOT_FOUND)

                    raise PermissionDenied(SEER_PERMISSION_DENIED)

                return Response(handoff_result, status=status.HTTP_202_ACCEPTED)
            case "open_pr":
                if resolved_run_id is None:
                    return Response(
                        {"detail": "run_id is required for open_pr"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                try:
                    trigger_push_changes(
                        group,
                        resolved_run_id,
                        legacy_billing_origin=autofix_legacy_origin(request),
                        referrer=referrer,
                        repo_name=data.get("repo_name"),
                        author=commit_author_for_user(
                            request.user,
                            group.organization.id,
                            referrer="autofix_open_pr",
                        ),
                        user=acting_user(request.user),
                    )
                except SeerOutOfCreditsException as e:
                    return seer_out_of_credits_response(
                        SEER_AUTOFIX_CONTINUE_OUT_OF_CREDITS_DETAIL, e.denial_reason
                    )
                except SeerPermissionError:
                    return Response(status=status.HTTP_404_NOT_FOUND)

                run_id, sentry_run_id = resolved_run_id, resolved_sentry_run_id
            case "pr_iteration":
                if resolved_run_id is None:
                    return Response(
                        {"detail": "run_id is required for pr_iteration"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                user_id = acting_user_id(request.user)
                if user_id is None:
                    raise PermissionDenied(SEER_PERMISSION_DENIED)

                error_response = handle_ui_feedback(
                    group=group,
                    run_id=resolved_run_id,
                    user_id=user_id,
                    user_feedback=user_context,
                    referrer=referrer,
                )
                if error_response is not None:
                    return error_response

                run_id, sentry_run_id = resolved_run_id, resolved_sentry_run_id

            case _:
                # New runs require Seer setup (SCM integration and linked
                # repos), mirroring the frontend gate in AutofixContent. The
                # handoff/open_pr/pr_iteration steps and continuations
                # (resolved_run_id is not None) are never gated here.
                if is_autofix_kickoff:
                    setup_code = _check_autofix_setup(group.organization, group.project)
                    if setup_code is not None:
                        return Response(
                            {
                                "detail": AUTOFIX_SETUP_REQUIRED_DETAIL[setup_code],
                                "code": setup_code,
                            },
                            status=status.HTTP_409_CONFLICT,
                        )

                    if not cache.add(f"autofix:new-run:{group.id}", True, timeout=90):
                        return _run_in_flight_response(NEW_RUN_IN_FLIGHT_DETAIL, None, None)
                    try:
                        latest_state = get_autofix_agent_state(group.organization, group.id)
                    except Exception:
                        logger.exception(
                            "autofix.new_run.in_flight_check_failed", extra={"group_id": group.id}
                        )
                        latest_state = None
                    if latest_state is not None and latest_state.status == "processing":
                        cache.delete(f"autofix:new-run:{group.id}")
                        return _run_in_flight_response(
                            NEW_RUN_IN_FLIGHT_DETAIL, latest_state.run_id, None
                        )

                billing_feature: int | None = None
                if resolved_run_id is not None:
                    try:
                        run_state = get_autofix_run_state(group, resolved_run_id)
                    except SeerPermissionError as e:
                        if _is_unknown_run_id_error(e):
                            return Response(status=status.HTTP_404_NOT_FOUND)
                        raise PermissionDenied(SEER_PERMISSION_DENIED)
                    billing_feature = get_run_billing_feature(run_state)

                    # A continued run keeps the stopping point it started with, and the
                    # completion hook acts on it after this step, so gate on it too.
                    _require_publish_scope(
                        request,
                        group,
                        step,
                        {get_run_stopping_point(group.organization, resolved_run_id, run_state)},
                    )

                    # Seer accepts a step while one is still processing, and the two
                    # workers then write to the same run state; a truncating re-run
                    # even deletes the blocks the live worker is appending to. Refuse
                    # the step and hand back the run in flight, so a caller that can
                    # recover silently has the ids to poll.
                    #
                    # The code, not the detail text, is what callers branch on: this
                    # 409 is recoverable, the re-run 409 below is not.
                    if run_state.status == "processing":
                        return _run_in_flight_response(
                            "A step is already running for this autofix run",
                            resolved_run_id,
                            resolved_sentry_run_id,
                        )

                    if is_single_run(run_state):
                        return Response(
                            {"detail": SINGLE_RUN_STEP_DETAIL}, status=status.HTTP_409_CONFLICT
                        )

                    # A truncating re-run would strand a PR/coding agent (they live
                    # outside the blocks). Refuse it, mirroring the frontend gate.
                    if data.get("insert_index") is not None and (
                        run_state.get_created_pull_request_states() or run_state.coding_agents
                    ):
                        return Response(
                            {
                                "detail": "Cannot re-run a step after a pull request or coding agent has started"
                            },
                            status=status.HTTP_409_CONFLICT,
                        )

                # The client can supply referrer. Resolve attribution from the request instead.
                if is_autofix_kickoff:
                    billing_feature = billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS
                    actor = resolve_action_actor(request)
                    source = resolve_action_source(request)
                    if actor.actor_type == GroupActorType.SENTRY_APP:
                        billing_feature = billing.SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS
                    elif source == ActionSource.WEB:
                        billing_feature = billing.SEER_BILLING_FEATURE_AUTOFIX_WEB
                    with action_context_scope(
                        source=source,
                        actor=actor,
                    ):
                        Activity.objects.create_group_activity(
                            group,
                            ActivityType.TRIGGER_AUTOFIX,
                            user_id=(
                                actor.actor_id if actor.actor_type == GroupActorType.USER else None
                            ),
                            data={"referrer": referrer.value},
                            send_notification=False,
                        )

                try:
                    run = trigger_autofix_agent(
                        **(
                            LegacyBillingHint(legacy_billing_origin=autofix_legacy_origin(request))
                            if resolved_run_id is not None and not billing_feature
                            else LegacyBillingHint()
                        ),
                        group=group,
                        step=AutofixStep(step),
                        referrer=referrer,
                        billing_feature=billing_feature,
                        stopping_point=(
                            AutofixStoppingPoint(stopping_point) if stopping_point else None
                        ),
                        run_id=resolved_run_id,
                        user_context=user_context,
                        insert_index=data.get("insert_index"),
                        user=acting_user(request.user),
                        # TRIGGER_AUTOFIX attributes a kickoff, so only steps the
                        # user continues (or codes directly) carry them as the actor.
                        actor_user_id=(
                            acting_user_id(request.user)
                            if not is_autofix_kickoff or step == AutofixStep.CODE_CHANGES.value
                            else None
                        ),
                    )
                except NoSeerQuotaException:
                    return Response(
                        {"detail": "No budget for Seer Autofix.", "code": SEER_OUT_OF_QUOTA_CODE},
                        status=status.HTTP_402_PAYMENT_REQUIRED,
                    )
                except SeerOutOfCreditsException as e:
                    return seer_out_of_credits_response(
                        (
                            SEER_AUTOFIX_START_OUT_OF_CREDITS_DETAIL
                            if resolved_run_id is None
                            else SEER_AUTOFIX_CONTINUE_OUT_OF_CREDITS_DETAIL
                        ),
                        e.denial_reason,
                    )
                except SeerPermissionError as e:
                    if _is_unknown_run_id_error(e):
                        return Response(status=status.HTTP_404_NOT_FOUND)
                    raise PermissionDenied(SEER_PERMISSION_DENIED)
                finally:
                    if is_autofix_kickoff:
                        cache.delete(f"autofix:new-run:{group.id}")

                run_id = run.seer_run_state_id
                if is_single_run_record(run):
                    feature_id = SINGLE_RUN_FEATURE_ID

                if is_autofix_kickoff:
                    sentry_run_id = str(run.uuid)
                else:
                    sentry_run_id = resolved_sentry_run_id

        if resolved_run_id is not None:
            record_manual_continuation(request, run_id=resolved_run_id)

        kickoff_body = {
            "run_id": run_id,
            "sentry_run_id": sentry_run_id,
            "feature_id": feature_id,
        }
        return Response(kickoff_body, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        operation_id="getOrganizationIssueAutofixState",
        summary="Retrieve Seer Issue Fix State",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
            OpenApiParameter(
                name="llmFormat",
                location=OpenApiParameter.QUERY,
                required=False,
                type=str,
                enum=list(VALID_FORMATS),
                description=(
                    "If set, adds a `formatted` field to the response with the autofix rendered "
                    "as the requested format for LLM consumption."
                ),
            ),
        ],
        responses={
            200: inline_sentry_response_serializer("AutofixStateResponse", AutofixStateResponse),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=AutofixExamples.AUTOFIX_GET_RESPONSE,
    )
    def get(self, request: Request, group: Group) -> Response[AutofixStateResponse]:
        """
        Retrieve the current detailed state of an issue fix process for a specific issue including:

        - Current status
        - Steps performed and their outcomes
        - Repository information and permissions
        - Root Cause Analysis
        - Proposed Solution
        - Generated code changes
        """
        try:
            state = get_autofix_agent_state(group.organization, group.id)
        except SeerPermissionError as e:
            raise PermissionDenied(str(e))

        if state is None:
            return Response({"autofix": None})

        user_id = acting_user_id(request.user)
        if state.coding_agents and user_id:
            agent_providers = {a.provider for a in state.coding_agents.values()}
            if CodingAgentProviderType.GITHUB_COPILOT_AGENT in agent_providers:
                poll_github_copilot_agents(
                    coding_agents=state.coding_agents,
                    user_id=user_id,
                    organization_id=group.organization.id,
                    run_id=state.run_id,
                    group_id=group.id,
                )
            if CodingAgentProviderType.CLAUDE_CODE_AGENT in agent_providers:
                poll_claude_code_agents(
                    coding_agents=state.coding_agents,
                    organization_id=group.organization.id,
                    run_id=state.run_id,
                    group_id=group.id,
                )

        run = get_seer_run(state.run_id, group.organization)
        visible = state if has_elevated_mode(request) else redact_autofix_prompts(state)
        blocks = [block.dict() for block in visible.blocks]
        single_run = is_single_run(state)
        if single_run:
            for block in blocks:
                block["artifacts"] = rename_single_run_root_cause(block["artifacts"])
        return Response(
            {
                "autofix": {
                    "run_id": state.run_id,
                    "sentry_run_id": str(run.uuid) if run else None,
                    "feature_id": SINGLE_RUN_FEATURE_ID if single_run else AUTOFIX_FEATURE_ID,
                    "status": state.status,
                    "failure_reason": state.failure_reason,
                    "credit_denial_reason": state.credit_denial_reason,
                    "billing_feature": state.billing_feature,
                    "blocks": blocks,
                    "updated_at": state.updated_at,
                    "pending_user_input": (
                        state.pending_user_input.dict() if state.pending_user_input else None
                    ),
                    "repo_pr_states": {
                        repo: pr_state.dict() for repo, pr_state in state.repo_pr_states.items()
                    },
                    "coding_agents": {
                        agent_id: agent.dict() for agent_id, agent in state.coding_agents.items()
                    },
                    **get_pr_iteration_state_fields(group.organization, state, run),
                }
            }
        )
