from __future__ import annotations

import logging
import re
from typing import Any

import sentry_sdk
from pydantic import BaseModel
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_SEER_AGENT,
)

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.auth.elevated_mode import has_elevated_mode
from sentry.auth.principal import acting_user, acting_user_id
from sentry.constants import ENABLE_SEER_CODING_DEFAULT
from sentry.demo_mode.utils import is_demo_mode_enabled, is_demo_org, is_demo_user
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.agent.client_utils import (
    chat_prompt_to_markdown,
    has_seer_agent_access_with_detail,
    snapshot_to_markdown,
)
from sentry.seer.agent.investigation_context import (
    build_completed_investigation_context,
    get_investigation_chat_notebook,
)
from sentry.seer.agent.model_selection import (
    CHAT_RUN_SOURCES,
    ModelSelection,
    ModelSelectionSerializer,
    can_pick_chat_model,
    get_chat_model_selection,
    get_default_chat_model_selection,
    offers_chat_models,
)
from sentry.seer.agent.scm_connect_analytics import (
    record_scm_connect_new_message,
    record_scm_connect_shown,
)
from sentry.seer.autofix.constants import (
    AUTOFIX_RUN_SCOPES,
    PUBLISH_SCOPES,
    AutofixReferrer,
)
from sentry.seer.autofix.exceptions import SeerOutOfCreditsException
from sentry.seer.autofix.feature.dispatch import continue_single_run, get_run_billing_feature
from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.prompt_redaction import redact_autofix_prompts
from sentry.seer.autofix.single_run import is_single_run
from sentry.seer.credits import SeerOperation, check_seer_operation, get_denial_reason
from sentry.seer.endpoints.group_ai_autofix import RUN_IN_FLIGHT_CODE
from sentry.seer.endpoints.utils import (
    SEER_AGENT_CHAT_OUT_OF_CREDITS_DETAIL,
    ResolvedSeerRun,
    record_manual_continuation,
    refuse_service_account_token,
    resolve_seer_run,
    seer_out_of_credits_response,
)
from sentry.seer.models import SeerApiError, SeerPermissionError
from sentry.seer.models.run import SeerAgentRun
from sentry.seer.seer_setup import has_seer_access_with_detail
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import json

logger = logging.getLogger(__name__)

_RETRY_NOT_ALLOWED_DETAIL = "This message can't be retried."


_CODE_MODE_VALUES = frozenset({"off", "only"})

_DASHBOARD_GENERATE_RUN_SOURCE = "dashboard_generate"

# The UI entry point that started a chat (e.g. "command_palette.tab"), recorded as
# SeerRun.referrer. Entry points are frontend-owned and keep growing (command palette,
# Autofix, "Ask Seer" prompts, investigations), so any dotted identifier is accepted without
# a backend change; anything else is dropped rather than rejected so it never fails a chat.
_CHAT_REFERRER_RE = re.compile(r"[a-z0-9_]+(?:\.[a-z0-9_]+)*")


class SeerAgentChatStateResponse(BaseModel):
    session: SeerRunState
    sentry_run_id: str | None
    owner_only: bool
    # Whether the run is a chat, the only kind of run a user picks the model for.
    is_chat: bool
    feature_id: str | None = None
    billing_feature: int | None = None


class CodeModeField(serializers.Field[str | None, str | None, str | None, object]):
    """Accepts 'off'|'only', plus the retired 'on' and booleans from stored frontend settings.

    True and 'on' read as 'only'. DRF's CharField rejects raw booleans before the field-level
    validator runs, so coercion happens in to_internal_value instead.
    """

    def to_internal_value(self, data: object) -> str | None:
        if data is None:
            return None
        if data is True:
            return "only"
        if data is False:
            return "off"
        if isinstance(data, str):
            lowered = data.lower()
            if lowered in ("true", "on"):
                return "only"
            if lowered in ("false",):
                return "off"
            if lowered in _CODE_MODE_VALUES:
                return lowered
        raise serializers.ValidationError(f"Invalid value '{data}'. Must be 'off' or 'only'.")

    def to_representation(self, value: object) -> str | None:
        if value is None:
            return None
        return str(value)


class PageLocationSerializer(serializers.Serializer):
    """Where the user was in the UI when they sent the message.

    Every field is optional: older clients omit the object entirely, and pages
    that cannot report a route still send a URL. Seer renders whatever arrives.
    """

    url = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    name = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    params = serializers.DictField(required=False, allow_null=True, default=None)
    query = serializers.DictField(required=False, allow_null=True, default=None)


class SeerAgentChatSerializer(serializers.Serializer):
    query = serializers.CharField(
        required=True,
        allow_blank=False,
        help_text="The user's query to send to the Seer Agent.",
    )
    insert_index = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Optional index to insert the message at.",
    )
    retry_block_id = serializers.CharField(
        required=False,
        allow_null=True,
        max_length=128,
        help_text="Optional ID of the user message being retried.",
    )
    retry_input_revision = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="Optional input_revision of the run state being retried.",
    )
    on_page_context = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Optional context from the user's screen.",
    )
    page_name = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        help_text="The UI page name where the request originated (e.g., route string).",
    )
    page_location = PageLocationSerializer(
        required=False,
        allow_null=True,
        default=None,
        help_text="Where the user was in the UI: url, route pattern, and route/query params.",
    )
    sent_at = serializers.ListField(
        child=serializers.CharField(max_length=64, allow_blank=True),
        required=False,
        allow_null=True,
        allow_empty=True,
        max_length=4,
        default=None,
        help_text=(
            "Client-rendered send times, e.g. local time with its zone name plus the "
            "same instant in UTC. Passed through to the agent as display strings."
        ),
    )
    override_ce_enable = serializers.BooleanField(
        required=False,
        default=True,
        help_text="Override context engine rollout flag (applies to reasoning platform only).",
    )
    override_code_mode_enable = CodeModeField(
        required=False,
        default=None,
        allow_null=True,
        help_text="Override code mode tools: 'off' or 'only'.",
    )
    ui_tools = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        help_text="JSON-encoded tool definitions for client-side UI tools.",
    )
    chat_prompt = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        help_text="The question an 'Ask Seer' entry point showed the user, which this query answers.",
    )
    chat_prompt_context = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        help_text="JSON-encoded context for the chat prompt: what the entry point was about.",
    )
    investigation_id = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=2**63 - 1,
        help_text="Optional notebook ID for the investigation's Ask Seer action.",
    )
    referrer = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        default=None,
        max_length=64,
        help_text="The UI entry point that started a new chat. Ignored when continuing a run.",
    )
    model_selection = ModelSelectionSerializer(
        required=False,
        allow_null=True,
        default=None,
        help_text=(
            "The model and reasoning effort for this message and the ones after it. Only "
            "organizations with token-billed Seer can pick them, and a new chat takes one only "
            "with the seer-chat-model-selection flag."
        ),
    )


class OrganizationSeerAgentChatPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:read"],
        "POST": ["org:read"],
    }

    # Allow POST requests in demo mode to showcase Seer Agent
    DEMO_ALLOWED_METHODS = (*SAFE_METHODS, "POST")

    def has_permission(self, request: Request, view: APIView) -> bool:
        if is_demo_user(request.user):
            if not is_demo_mode_enabled() or request.method not in self.DEMO_ALLOWED_METHODS:
                return False
            return True
        if request.method == "POST":
            refuse_service_account_token(request)
        return super().has_permission(request, view)

    def has_object_permission(self, request: Request, view: APIView, obj: Any) -> bool:
        if is_demo_user(request.user):
            if not is_demo_mode_enabled() or request.method not in self.DEMO_ALLOWED_METHODS:
                return False
            org = obj.organization if hasattr(obj, "organization") else obj
            if not is_demo_org(org):
                return False
            return True
        return super().has_object_permission(request, view, obj)


def _is_dashboard_generate_run(organization: Organization, resolved: ResolvedSeerRun) -> bool:
    """A run that may be read or continued without explorer access.

    Explorer chats are not included, so a saved run_id stops working once open
    membership is turned off.
    """
    return SeerAgentRun.objects.filter(
        run__organization_id=organization.id,
        run__seer_run_state_id=resolved.seer_run_state_id,
        source=_DASHBOARD_GENERATE_RUN_SOURCE,
    ).exists()


# The state response's fields about picking the model, which only token-billed organizations do.
_MODEL_PICK_FIELDS: dict[int | str, Any] = {"is_chat": True, "session": {"model_selection": True}}


def _is_chat_run(resolved: ResolvedSeerRun) -> bool:
    return resolved.source in CHAT_RUN_SOURCES


def _get_starting_model_selection(
    organization_id: int, user_id: int | None
) -> ModelSelection | None:
    """What a new chat starts on: the user's last pick, else the default."""
    if user_id is not None:
        try:
            return get_chat_model_selection(organization_id, user_id)
        except Exception:
            # The pick only chooses the model, so a control silo outage shouldn't fail the
            # message.
            logger.exception(
                "seer.agent_chat.read_model_selection_failed",
                extra={"organization_id": organization_id, "user_id": user_id},
            )
    return get_default_chat_model_selection()


def _maybe_reply_to_single_run(
    request: Request,
    organization: Organization,
    resolved: ResolvedSeerRun,
    reply: str,
    retry_block_id: str | None,
    retry_input_revision: int | None,
    *,
    investigation_prompt: bool,
) -> Response | None:
    """Continue an Autofix single run with the reply; None if the run isn't one."""
    single_run = (
        SeerAgentRun.objects.filter(
            run__organization_id=organization.id,
            run__seer_run_state_id=resolved.seer_run_state_id,
            source=SINGLE_RUN_FEATURE_ID,
            group__isnull=False,
        )
        .select_related("run", "group__project")
        .first()  # noqa: S035
    )
    replier = acting_user(request.user)
    if single_run is None or single_run.group is None or replier is None:
        return None

    if investigation_prompt:
        return Response({"detail": "Start a new chat to ask about this investigation."}, status=409)

    project = single_run.group.project
    if not request.access.has_any_project_scope(project, AUTOFIX_RUN_SCOPES):
        raise PermissionDenied("You do not have access to this run.")
    try:
        run_state = SeerAgentClient(organization, request.user).get_run(
            run_id=resolved.seer_run_state_id
        )
        if run_state.status == "processing":
            return Response(
                {
                    "detail": "This run is still working",
                    "code": RUN_IN_FLIGHT_CODE,
                    "run_id": resolved.seer_run_state_id,
                    "sentry_run_id": resolved.uuid,
                },
                status=409,
            )
        continue_single_run(
            single_run,
            single_run.group,
            reply,
            referrer=AutofixReferrer.SEER_EXPLORER,
            billing_feature=get_run_billing_feature(run_state),
            user=replier,
            can_publish=request.access.has_any_project_scope(project, PUBLISH_SCOPES),
            retry_block_id=retry_block_id,
            retry_input_revision=retry_input_revision,
        )
    except SeerOutOfCreditsException as e:
        return seer_out_of_credits_response(SEER_AGENT_CHAT_OUT_OF_CREDITS_DETAIL, e.denial_reason)
    except SeerApiError as e:
        if e.status == 404:
            return Response({"session": None}, status=404)
        if retry_block_id and e.status == 409:
            return Response({"detail": _RETRY_NOT_ALLOWED_DETAIL}, status=409)
        sentry_sdk.capture_exception(e)
        return Response({"detail": "Failed to start or continue chat session"}, status=500)
    except ValueError:
        logger.exception("Error getting agent run state")
        return Response({"session": None}, status=404)
    return Response({"run_id": resolved.seer_run_state_id, "sentry_run_id": resolved.uuid})


@cell_silo_endpoint
class OrganizationSeerAgentChatEndpoint(OrganizationEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.IP: RateLimit(limit=25, window=60),
                RateLimitCategory.USER: RateLimit(limit=25, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=100, window=60 * 60),
            },
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=100, window=60),
                RateLimitCategory.USER: RateLimit(limit=100, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=1000, window=60),
            },
        }
    )
    permission_classes = (OrganizationSeerAgentChatPermission,)

    def get(
        self, request: Request, organization: Organization, run_id: str | None = None
    ) -> Response:
        """
        Get the current state of a Seer Agent session.
        """
        has_access, error = has_seer_agent_access_with_detail(organization, request.user)

        has_seer_access, _ = has_seer_access_with_detail(organization)

        if not run_id:
            if not has_access:
                raise PermissionDenied(error)
            return Response({"session": None}, status=404)

        if not has_access and not has_seer_access:
            raise PermissionDenied(error)

        resolved = resolve_seer_run(run_id, organization)
        if isinstance(resolved, Response):
            return resolved

        if not has_access and not _is_dashboard_generate_run(organization, resolved):
            raise PermissionDenied(error)

        try:
            client = SeerAgentClient(organization, request.user)
            state = client.get_run(run_id=resolved.seer_run_state_id)
            record_scm_connect_shown(
                organization,
                acting_user_id(request.user),
                resolved.seer_run_state_id,
                state,
                can_install_integrations=request.access.has_scope("org:integrations"),
            )
            session = state if has_elevated_mode(request) else redact_autofix_prompts(state)
            response = SeerAgentChatStateResponse(
                session=session,
                sentry_run_id=resolved.uuid,
                owner_only=resolved.owner_only,
                is_chat=_is_chat_run(resolved),
                feature_id=SINGLE_RUN_FEATURE_ID if is_single_run(state) else None,
                billing_feature=state.billing_feature,
            )
            return Response(
                response.dict(
                    exclude=(
                        None
                        if offers_chat_models(organization, request.user)
                        else _MODEL_PICK_FIELDS
                    )
                )
            )
        except SeerPermissionError as e:
            raise PermissionDenied(e.message) from e
        except SeerApiError as e:
            sentry_sdk.capture_exception(e)
            if e.status == 404:
                return Response({"session": None}, status=404)
            return Response(
                {"detail": "Failed to fetch run state"},
                status=500,
            )
        except ValueError:
            logger.exception("Error getting agent run state")
            return Response({"session": None}, status=404)

    def post(
        self, request: Request, organization: Organization, run_id: str | None = None
    ) -> Response:
        """
        Start a new chat session or continue an existing one.

        Parameters:
        - run_id: Optional session ID to continue an existing session (from URL).
        - query: The user's query.
        - insert_index: Optional index to insert the message at. Ignored without retry_block_id,
          and for Autofix single runs, where Seer finds the retried message itself.
        - retry_block_id: Optional ID of the user message being retried.
        - retry_input_revision: Optional input_revision last seen. Not checked if omitted.
        - on_page_context: Optional context from the user's screen.
        - model_selection: Optional {model, reasoning_effort}, from this message on. Honored
          only for token-billed organizations, and on a new chat only with the
          seer-chat-model-selection flag.

        Returns:
        - run_id: The numeric Seer run id.
        - sentry_run_id: The run's UUID (when a mirror row exists).
        """
        has_access, error = has_seer_agent_access_with_detail(organization, request.user)

        has_seer_access, _ = has_seer_access_with_detail(organization)
        if not has_access and (run_id is None or not has_seer_access):
            raise PermissionDenied(error)

        # Without the rollout flag, new chats keep Seer's default. We still take a pick on a
        # started chat, so a chat on a picked model can move off a retired one.
        can_pick_model = (
            offers_chat_models(organization, request.user)
            if run_id is not None
            else can_pick_chat_model(organization, request.user)
        )
        data = request.data
        if not can_pick_model and "model_selection" in data:
            # We ignore a pick from an organization that can't pick, so we don't check it against
            # models it can't pick either.
            data = data.copy()
            data.pop("model_selection")
        serializer = SeerAgentChatSerializer(data=data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        validated_data = serializer.validated_data
        query = validated_data["query"]
        retry_block_id = validated_data.get("retry_block_id")
        insert_index = validated_data.get("insert_index") if retry_block_id else None
        on_page_context = validated_data.get("on_page_context")
        page_name = validated_data.get("page_name")
        page_location = validated_data.get("page_location")
        sent_at = validated_data.get("sent_at")
        override_ce_enable = validated_data["override_ce_enable"]
        override_code_mode_enable = validated_data.get("override_code_mode_enable")
        ui_tools = validated_data.get("ui_tools")
        chat_prompt = validated_data.get("chat_prompt")
        chat_prompt_context = validated_data.get("chat_prompt_context")
        referrer = validated_data.get("referrer")
        requested_model_selection: ModelSelection | None = validated_data.get("model_selection")

        chat_prompt_enabled = bool(chat_prompt) and features.has(
            "organizations:seer-explorer-chat-prompts", organization, actor=request.user
        )
        investigation_id = validated_data.get("investigation_id") if chat_prompt_enabled else None
        investigation_context = None
        if investigation_id is not None:
            user = acting_user(request.user)
            if user is None:
                raise PermissionDenied
            notebook = get_investigation_chat_notebook(
                organization=organization,
                notebook_id=investigation_id,
                user=user,
                access=request.access,
            )
            investigation_context = build_completed_investigation_context(notebook, user=user)
            if investigation_context is not None:
                chat_prompt_context = None

        # If the frontend sent a structured LLMContext JSON snapshot, convert to markdown.
        if on_page_context:
            try:
                snapshot = json.loads(on_page_context)
                if isinstance(snapshot, dict) and "nodes" in snapshot:
                    if investigation_context is not None:
                        snapshot["nodes"] = [
                            node
                            for node in snapshot["nodes"]
                            if not (
                                isinstance(node, dict)
                                and node.get("nodeType") == "investigation"
                                and isinstance(node_data := node.get("data"), dict)
                                and str(node_data.get("id")) == str(investigation_id)
                            )
                        ]
                    on_page_context = snapshot_to_markdown(snapshot)
            except (json.JSONDecodeError, TypeError, AttributeError):
                pass

        # Stored on the user message for display; the agent sees it only as page context,
        # which Seer wraps as untrusted. Appended so the page's own lines stay first.
        prompt_metadata: dict[str, str] | None = None
        if chat_prompt_enabled and chat_prompt:
            prompt_metadata = {"chat_prompt": chat_prompt}
            if investigation_id is not None:
                prompt_metadata["chat_prompt_investigation_id"] = str(investigation_id)
            context: Any = None
            if chat_prompt_context:
                prompt_metadata["chat_prompt_context"] = chat_prompt_context
                try:
                    context = json.loads(chat_prompt_context)
                except json.JSONDecodeError:
                    context = chat_prompt_context
            section = chat_prompt_to_markdown(chat_prompt, context)
            on_page_context = f"{on_page_context}\n\n{section}" if on_page_context else section

        if investigation_context is not None:
            on_page_context = "\n\n".join(
                part for part in (on_page_context, investigation_context) if part
            )

        resolved: ResolvedSeerRun | None = None
        if run_id:
            user_id = acting_user_id(request.user)
            if user_id is None:
                raise PermissionDenied("A user account is required to continue a conversation.")
            result = resolve_seer_run(
                run_id, organization, for_continue=True, user_id=user_id, access=request.access
            )
            if isinstance(result, Response):
                return result
            resolved = result

            single_run_response = _maybe_reply_to_single_run(
                request,
                organization,
                resolved,
                query,
                retry_block_id,
                validated_data.get("retry_input_revision"),
                investigation_prompt=investigation_id is not None,
            )
            if single_run_response is not None:
                if single_run_response.status_code == 200:
                    record_manual_continuation(request, run_id=resolved.seer_run_state_id)
                return single_run_response

        is_dashboard_generate_run = resolved is not None and _is_dashboard_generate_run(
            organization, resolved
        )
        if not has_access and not is_dashboard_generate_run:
            raise PermissionDenied(error)
        # Do not bill for dashboard generation.
        if not is_dashboard_generate_run:
            credits = check_seer_operation(
                organization, SEER_BILLING_FEATURE_SEER_AGENT, SeerOperation.AGENT_CHAT_MESSAGE
            )
            if not credits.has_enough_credits:
                return seer_out_of_credits_response(
                    SEER_AGENT_CHAT_OUT_OF_CREDITS_DETAIL, get_denial_reason(credits)
                )

        model_selection: ModelSelection | None = None
        if can_pick_model:
            if resolved is None:
                model_selection = requested_model_selection or _get_starting_model_selection(
                    organization.id, acting_user_id(request.user)
                )
            elif _is_chat_run(resolved):
                # Without a pick we send none, so Seer keeps the chat's model.
                model_selection = requested_model_selection

        try:
            # Seer only exposes write_pull_request when coding is also on.
            has_create_pr = features.has(
                "organizations:ask-seer-create-pr", organization, actor=request.user
            )
            enable_coding = has_create_pr and organization.get_option(
                "sentry:enable_seer_coding", ENABLE_SEER_CODING_DEFAULT
            )

            # The frontend override can still turn Code Mode off to compare with the classic tools.
            enable_code_mode_tools = override_code_mode_enable or "only"

            client = SeerAgentClient(
                organization,
                request.user,
                is_interactive=True,
                enable_coding=enable_coding,
                enable_write_pull_request=has_create_pr,
                enable_code_mode_tools=enable_code_mode_tools,
                enable_investigation_tools=True,
                enable_inbox_tools=True,
                # Members are asked too: they can't install integrations, but the popup lets them
                # request one from the owners.
                enable_scm_connect_prompt=features.has(
                    "organizations:ask-seer-scm-connect-prompt", organization, actor=request.user
                ),
                reasoning_effort="medium",
            )
            if resolved is not None:
                # Continue existing conversation
                client.continue_run(
                    run_id=resolved.seer_run_state_id,
                    prompt=query,
                    prompt_metadata=prompt_metadata,
                    insert_index=insert_index,
                    retry_block_id=retry_block_id,
                    retry_input_revision=validated_data.get("retry_input_revision"),
                    on_page_context=on_page_context,
                    page_name=page_name,
                    page_location=page_location,
                    sent_at=sent_at,
                    ui_tools=ui_tools,
                    request=request,
                    model_selection=model_selection,
                )
                record_manual_continuation(request, run_id=resolved.seer_run_state_id)
                # A new message closes a popup still asking to fix repository access.
                record_scm_connect_new_message(
                    organization, acting_user_id(request.user), resolved.seer_run_state_id
                )
                return Response(
                    {"run_id": resolved.seer_run_state_id, "sentry_run_id": resolved.uuid}
                )

            # Start new conversation
            run = client.start_run(
                prompt=query,
                prompt_metadata=prompt_metadata,
                on_page_context=on_page_context,
                page_name=page_name,
                page_location=page_location,
                sent_at=sent_at,
                ui_tools=ui_tools,
                override_ce_enable=override_ce_enable,
                metadata=(
                    {"referrer": referrer}
                    if referrer and _CHAT_REFERRER_RE.fullmatch(referrer)
                    else None
                ),
                request=request,
                enable_turn_queue=features.has(
                    "organizations:seer-explorer-turn-queue", organization, actor=request.user
                ),
                model_selection=model_selection,
            )
            return Response({"run_id": run.seer_run_state_id, "sentry_run_id": str(run.uuid)})
        except SeerPermissionError as e:
            raise PermissionDenied(e.message) from e
        except SeerApiError as e:
            if retry_block_id and e.status == 409:
                return Response({"detail": _RETRY_NOT_ALLOWED_DETAIL}, status=409)
            sentry_sdk.capture_exception(e)
            return Response(
                {"detail": "Failed to start or continue chat session"},
                status=500,
            )
