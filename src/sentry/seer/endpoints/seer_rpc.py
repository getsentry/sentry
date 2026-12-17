import datetime
import hashlib
import hmac
import logging
import uuid
from dataclasses import dataclass
from enum import Enum
from typing import Any, TypedDict

import sentry_sdk
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ObjectDoesNotExist
from google.protobuf.json_format import MessageToDict
from google.protobuf.timestamp_pb2 import Timestamp as ProtobufTimestamp
from pydantic import BaseModel
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotFound,
    ParseError,
    PermissionDenied,
    Throttled,
)
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_protos.snuba.v1.endpoint_trace_item_details_pb2 import TraceItemDetailsRequest
from sentry_protos.snuba.v1.request_common_pb2 import RequestMeta, TraceItemType
from sentry_sdk import traces

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import AuthenticationSiloLimit, StandardAuthentication
from sentry.api.base import Endpoint, internal_cell_silo_endpoint
from sentry.api.client_kind import ClientKind, client_kind_scope
from sentry.api.endpoints.project_trace_item_details import convert_rpc_attribute_to_json
from sentry.auth.access import ServiceAccountAccess, from_service_account_auth
from sentry.constants import ObjectStatus
from sentry.features.base import OrganizationFeature
from sentry.hybridcloud.rpc.service import RpcAuthenticationSetupException, RpcResolutionException
from sentry.hybridcloud.rpc.sig import SerializableFunctionValueException
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.repository import Repository
from sentry.organizations.services.organization import organization_service
from sentry.pr_metrics.judge import update_pr_metrics
from sentry.replays.usecases.summarize import rpc_get_replay_summary_logs
from sentry.search.eap.types import SupportedTraceItemType
from sentry.seer.agent.context_engine_utils import get_instrumentation_types
from sentry.seer.agent.feature_delivery import DELIVERY_HANDLERS, FeatureRunStatus
from sentry.seer.agent.index_data import (
    rpc_get_issues_for_transaction,
    rpc_get_profiles_for_trace,
    rpc_get_trace_for_transaction,
    rpc_get_transactions_for_project,
)
from sentry.seer.agent.monitoring_providers import (
    get_monitoring_provider_connections as fetch_monitoring_provider_connections,
)
from sentry.seer.agent.monitoring_providers import (
    refresh_monitoring_provider_identity_token,
    refresh_monitoring_provider_integration_token,
)
from sentry.seer.agent.on_completion_hook import call_on_completion_hook
from sentry.seer.agent.tools import (
    execute_table_query,
    execute_timeseries_query,
    execute_trace_table_query,
    get_baseline_tag_distribution,
    get_event_details,
    get_group_assignees,
    get_issue_committers,
    get_issue_details,
    get_issue_ownership,
    get_log_attributes_for_trace,
    get_metric_attributes_for_trace,
    get_project_members,
    get_replay_metadata,
    get_repository_definition,
    get_team_members,
    rpc_get_profile_flamegraph,
    rpc_get_trace_waterfall,
)
from sentry.seer.assisted_query.discover_tools import (
    get_event_filter_key_values,
    get_event_filter_keys,
)
from sentry.seer.assisted_query.issues_tools import (
    execute_issues_query,
    get_filter_key_values,
    get_issue_filter_keys,
    get_issues_stats,
)
from sentry.seer.assisted_query.metrics_tools import get_metric_metadata
from sentry.seer.assisted_query.traces_tools import (
    get_attribute_names,
    get_attribute_values_with_substring,
)
from sentry.seer.auth import SeerRpcViewerContextAuthentication, verified_viewer_context
from sentry.seer.autofix.autofix_tools import get_error_event_details, get_profile_details
from sentry.seer.autofix.commit_author import commit_author_for_user
from sentry.seer.autofix.utils import read_preference_from_sentry_db
from sentry.seer.constants import SeerSCMProvider
from sentry.seer.endpoints.registry import SeerRpcMethod, seer_rpc
from sentry.seer.fetch_issues import by_error_type, by_function_name, by_text_query, utils
from sentry.seer.fetch_issues.utils import NoProjectsForRepoError, get_repo_and_projects
from sentry.seer.issue_detection import create_issue_occurrence
from sentry.seer.models.seer_api_models import SeerProjectPreference
from sentry.seer.public_caller import (
    ISSUE_SCOPED_METHODS,
    accessible_project,
    bind_public_seer_caller,
    issue_result_accessible,
    restrict_projects,
)
from sentry.seer.pull_requests import notify_seer_pr_created
from sentry.seer.seer_setup import get_supported_scm_providers
from sentry.seer.sentry_data_models import (
    CommitAuthorResponse,
    GetRepoInstallationIdErrorResponse,
    GetRepoInstallationIdSuccessResponse,
    HasRepoCodeMappingsResponse,
    MonitoringProviderConnectionsResponse,
    OrganizationFeaturesResponse,
    OrganizationProjectDetail,
    OrganizationProjectsResponse,
    OrganizationSlugResponse,
    ReferencedFixStatementsResponse,
    RefreshMonitoringProviderTokenErrorResponse,
    RefreshMonitoringProviderTokenSuccessResponse,
    SpanAttribute,
    SpanAttributesResponse,
)
from sentry.service_accounts.auth import authenticate_service_account
from sentry.silo.base import SiloMode
from sentry.snuba.referrer import Referrer
from sentry.users.services.user.service import user_service
from sentry.utils import metrics, snuba_rpc
from sentry.utils.env import in_test_environment
from sentry.utils.groupreference import find_fix_statements
from sentry.utils.snuba_rpc import SnubaRPCRateLimitExceeded
from sentry.viewer_context import (
    ActorType,
    get_acting_user_id,
    get_viewer_context,
    observe_viewer_context_propagation,
    viewer_context_from_header,
)

logger = logging.getLogger(__name__)


class ColumnDict(TypedDict):
    name: str
    type: str


class SortDict(TypedDict):
    name: str
    type: str
    descending: bool


class SpansResponse(TypedDict):
    data: list[dict[str, Any]]
    meta: dict[str, Any]


def compare_signature(url: str, body: bytes, signature: str) -> bool:
    """
    Compare request data + signature signed by one of the shared secrets.

    Once a key has been able to validate the signature other keys will
    not be attempted. We should only have multiple keys during key rotations.

    DEPRECATED: part of the HMAC RPC auth mechanism being retired in favor of
    signed ``X-Viewer-Context`` (see ``SeerRpcSignatureAuthentication``).
    """
    if not settings.SEER_RPC_SHARED_SECRET:
        raise RpcAuthenticationSetupException(
            "Cannot validate RPC request signatures without SEER_RPC_SHARED_SECRET"
        )

    if not signature.startswith("rpc0:"):
        logger.error("Seer RPC signature validation failed: invalid signature prefix")
        return False

    if not body:
        logger.error("Seer RPC signature validation failed: no body")
        return False

    try:
        # We aren't using the version bits currently.
        _, signature_data = signature.split(":", 2)

        signature_input = body

        for key in settings.SEER_RPC_SHARED_SECRET:
            computed = hmac.new(key.encode(), signature_input, hashlib.sha256).hexdigest()
            is_valid = hmac.compare_digest(computed.encode(), signature_data.encode())
            if is_valid:
                return True
    except Exception:
        logger.exception("Seer RPC signature validation failed")
        return False

    logger.error("Seer RPC signature validation failed")

    return False


def _int_arg(arguments: dict[str, Any], name: str) -> int | None:
    """The integer argument ``name``, or ``None`` when the call doesn't pass it.

    Arguments are caller-supplied JSON, so a value that isn't an integer is a 400, not a 500.
    """
    value = arguments.get(name)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ParseError(f"Invalid {name}")


def _org_id_arg(arguments: dict[str, Any]) -> int | None:
    """The org a call targets. Methods name it ``org_id`` or ``organization_id``."""
    if "org_id" in arguments:
        return _int_arg(arguments, "org_id")
    return _int_arg(arguments, "organization_id")


def _enforce_org_binding(arguments: dict[str, Any], organization_id: int | None) -> None:
    """Refuse a call whose ``org_id`` argument names another org than the viewer's."""
    arg_org_id = _org_id_arg(arguments)
    if arg_org_id is None:
        return

    if organization_id is None or arg_org_id != organization_id:
        metrics.incr(
            "seer.rpc.viewer_context_org_binding",
            tags={"outcome": "mismatch"},
        )
        raise PermissionDenied("Viewer context organization does not match request")


def _deny_service_account(reason: str, detail: str) -> PermissionDenied:
    metrics.incr("seer.rpc.service_account_scope", tags={"outcome": reason})
    return PermissionDenied(detail)


@dataclass(frozen=True)
class ServiceAccountCaller:
    """The service account Seer is calling for, resolved from its signed viewer context."""

    access: ServiceAccountAccess
    organization_id: int


@AuthenticationSiloLimit(SiloMode.CONTROL, SiloMode.CELL)
class SeerRpcSignatureAuthentication(StandardAuthentication):
    """
    Authentication for seer RPC requests.
    Requests are sent with an HMAC signed by a shared private key.

    DEPRECATED: this HMAC mechanism (backed by ``SEER_RPC_SHARED_SECRET``) is
    slated for removal. Seer<->Sentry auth is consolidating onto the signed
    ``X-Viewer-Context`` header (see ``SeerRpcViewerContextAuthentication``).
    Removal order: (1) this endpoint accepts viewer context [done],
    (2) Seer stops sending ``Rpcsignature``, (3) delete this class +
    ``compare_signature``, (4) retire ``SEER_RPC_SHARED_SECRET`` (only after
    step 2 --- an inbound signature with the secret unset raises).
    """

    token_name = b"rpcsignature"

    def accepts_auth(self, auth: list[bytes]) -> bool:
        if not auth or len(auth) < 2:
            return False
        return auth[0].lower() == self.token_name

    def authenticate_token(self, request: Request, token: str) -> tuple[Any, Any]:
        if not compare_signature(request.path_info, request.body, token):
            raise AuthenticationFailed("Invalid signature")

        sentry_sdk.get_isolation_scope().set_tag("seer_rpc_auth", True)
        sentry_sdk.get_isolation_scope().set_attribute("seer_rpc_auth", True)

        return (AnonymousUser(), token)


@internal_cell_silo_endpoint
class SeerRpcServiceEndpoint(Endpoint):
    """
    DEPRECATED: The Sentry<>Seer RPC surface is being removed. Seer now reads
    Sentry data through the public Sentry API via codemode. Do not add new methods;
    add or extend a public API endpoint instead.

    RPC endpoint for seer microservice to call. Authenticated with a shared secret.
    Copied from the normal rpc endpoint and modified for use with seer.
    """

    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    # HMAC is listed first so it wins when a caller sends both credentials
    # (Seer sends both today), keeping this a no-op at rollout. The viewer
    # context authenticator only engages when there is no valid Rpcsignature.
    authentication_classes = (
        SeerRpcSignatureAuthentication,
        SeerRpcViewerContextAuthentication,
    )
    permission_classes = ()
    enforce_rate_limit = False

    @traces.trace
    def _is_authorized(self, request: Request) -> bool:
        return bool(request.auth) and isinstance(
            request.successful_authenticator,
            (SeerRpcSignatureAuthentication, SeerRpcViewerContextAuthentication),
        )

    def _enforce_viewer_context_org_binding(
        self, request: Request, arguments: dict[str, Any]
    ) -> None:
        """Bind a viewer-context-authenticated call to the signed context's org.

        This endpoint has no per-org access control — ``org_id`` is a trusted
        argument. That is safe for HMAC callers (only Seer holds the secret), but
        as viewer-context auth generalizes to any caller, an unforgeable VC for
        org A must not be usable to read org B. HMAC calls keep god-mode, except
        for service accounts (see ``_service_account_caller``).
        """
        if not isinstance(request.successful_authenticator, SeerRpcViewerContextAuthentication):
            return

        vc = verified_viewer_context(request)
        _enforce_org_binding(arguments, vc.organization_id if vc is not None else None)

    def _service_account_caller(
        self, request: Request, method_name: str
    ) -> ServiceAccountCaller | None:
        """The access of the service account Seer is calling for, if any.

        Seer signs the viewer context of the run it is serving. When that viewer is a
        service account, the call must stay inside the account's organization and
        linked projects, even though the HMAC signature alone would grant org-wide
        reads. Calls with no verifiable viewer context, or one for a user or Seer
        itself, return ``None`` and keep the existing behavior.
        """
        header = request.META.get("HTTP_X_VIEWER_CONTEXT")
        if not header:
            return None
        vc = viewer_context_from_header(header)
        if vc is None or vc.actor.type != ActorType.SERVICE_ACCOUNT:
            return None

        scope = service_account_method_scopes.get(method_name)
        if scope is None or scope == ServiceAccountScope.DENIED:
            raise _deny_service_account(
                "method_not_allowed", "This method is not available to service accounts"
            )

        resolved = authenticate_service_account(vc)
        if resolved is None:
            raise _deny_service_account("inactive_account", "Service account is not active")
        _, token = resolved
        if token.organization_id is None:
            raise _deny_service_account("inactive_account", "Service account is not active")
        # An account deactivated since it resolved gets no access rather than an account's.
        access = from_service_account_auth(token, token.organization_id)
        if not isinstance(access, ServiceAccountAccess):
            raise _deny_service_account("inactive_account", "Service account is not active")
        return ServiceAccountCaller(access=access, organization_id=token.organization_id)

    def _dispatch_for_service_account(
        self, method_name: str, arguments: dict[str, Any], caller: ServiceAccountCaller
    ) -> Any:
        scope = service_account_method_scopes[method_name]
        org_id = _org_id_arg(arguments)
        if scope == ServiceAccountScope.PROJECT:
            # Some project methods take no org argument; the project check binds them
            # to the account's org instead.
            if org_id is not None and org_id != caller.organization_id:
                raise _deny_service_account("org_mismatch", "Service account is in another org")
            project_id = _int_arg(arguments, "project_id")
            if (
                project_id is None
                or accessible_project(caller.access, caller.organization_id, project_id) is None
            ):
                raise _deny_service_account(
                    "project_not_accessible", "Service account cannot access this project"
                )
        elif org_id != caller.organization_id:
            # Every other method takes the org as an argument (a test enforces it), so a
            # missing one is refused instead of skipping the check.
            raise _deny_service_account("org_mismatch", "Service account is in another org")

        with bind_public_seer_caller(caller.access):
            result = seer_method_registry[method_name](**arguments)

        if scope == ServiceAccountScope.ISSUE and result is not None:
            if not issue_result_accessible(caller.access, result):
                metrics.incr(
                    "seer.rpc.service_account_scope", tags={"outcome": "issue_not_accessible"}
                )
                result = None
        return result

    @traces.trace
    def _dispatch_to_local_method(
        self,
        method_name: str,
        arguments: dict[str, Any],
        service_account: ServiceAccountCaller | None = None,
    ) -> Any:
        if method_name not in seer_method_registry:
            raise RpcResolutionException(f"Unknown method {method_name}")
        if service_account is not None:
            result = self._dispatch_for_service_account(method_name, arguments, service_account)
        else:
            # As seer is a single service, we just directly expose the methods instead of services.
            result = seer_method_registry[method_name](**arguments)
        # Convert Pydantic returns to dict so DRF's JSONRenderer can serialize.
        if isinstance(result, BaseModel):
            return result.dict()
        return result

    @traces.trace
    def post(self, request: Request, method_name: str) -> Response:
        sentry_sdk.set_tag("rpc.method", method_name)
        sentry_sdk.set_attribute("rpc.method", method_name)
        seer_referrer = request.headers.get("X-Seer-Referrer")
        if seer_referrer is not None:
            sentry_sdk.set_tag("rpc.referrer", seer_referrer)
            sentry_sdk.set_attribute("rpc.referrer", seer_referrer)

        # Observe whether the caller (seer) propagated X-Viewer-Context for this
        # method. ViewerContextMiddleware has already decoded the header into the
        # contextvar; we pass ctx=None explicitly when the header was absent so
        # the missing-VC signal fires (the middleware always falls back to an
        # empty-USER ctx, which would mask "header not sent").
        has_vc_header = bool(request.META.get("HTTP_X_VIEWER_CONTEXT"))
        observe_viewer_context_propagation(
            "seer_rpc_in",
            ctx=get_viewer_context() if has_vc_header else None,
            extra_attributes={"method": method_name},
        )

        if not self._is_authorized(request):
            raise PermissionDenied

        try:
            arguments: dict[str, Any] = request.data["args"]
        except KeyError as e:
            raise ParseError from e
        if not isinstance(arguments, dict):
            raise ParseError

        self._enforce_viewer_context_org_binding(request, arguments)

        service_account = (
            self._service_account_caller(request, method_name)
            if method_name in seer_method_registry
            else None
        )

        try:
            with client_kind_scope(ClientKind.SEER):
                result = self._dispatch_to_local_method(method_name, arguments, service_account)
        except RpcResolutionException as e:
            sentry_sdk.capture_exception()
            raise NotFound from e
        except SerializableFunctionValueException as e:
            sentry_sdk.capture_exception()
            raise ParseError from e
        except ObjectDoesNotExist as e:
            raise NotFound from e
        except SnubaRPCRateLimitExceeded as e:
            sentry_sdk.capture_exception()
            raise Throttled(detail="Rate limit exceeded") from e
        except APIException:
            raise
        except Exception as e:
            if in_test_environment():
                raise
            if settings.DEBUG:
                raise Exception(f"Problem processing seer rpc endpoint {method_name}") from e
            sentry_sdk.capture_exception()
            raise APIException from e
        return Response(data=result)


def get_organization_slug(*, org_id: int) -> OrganizationSlugResponse:
    org: Organization = Organization.objects.get(id=org_id)
    return OrganizationSlugResponse(slug=org.slug)


def get_commit_author(*, org_id: int) -> CommitAuthorResponse:
    """The viewer's GitHub identity, which Seer credits on the PRs its agent opens.

    The user comes from the signed viewer context, never an argument, so Seer can only
    credit whoever is driving the run.
    """
    viewer = get_viewer_context()
    user_id = get_acting_user_id(viewer)
    # HMAC callers aren't bound to ``org_id``, so check it against the viewer here.
    if viewer is None or viewer.organization_id != org_id or user_id is None:
        return CommitAuthorResponse()
    user = user_service.get_user(user_id=user_id)
    return CommitAuthorResponse(
        author=commit_author_for_user(user, org_id, referrer="seer_agent_write_pull_request")
    )


def find_referenced_fix_statements(*, org_id: int, text: str) -> ReferencedFixStatementsResponse:
    statements = find_fix_statements(text, org_id)
    return ReferencedFixStatementsResponse(
        statements=[line for line, _ in statements],
        short_ids=sorted(
            {
                group.qualified_short_id
                for _, groups in statements
                for group in groups
                if group.qualified_short_id
            }
        ),
    )


def get_organization_projects(*, org_id: int) -> OrganizationProjectsResponse:
    """Get all active projects with instrumentation types for an organization"""
    try:
        organization = Organization.objects.get(id=org_id)
    except Organization.DoesNotExist:
        return OrganizationProjectsResponse(projects=[])

    projects = [
        OrganizationProjectDetail(
            id=project.id,
            slug=project.slug,
            instrumentation=get_instrumentation_types(project),
        )
        for project in restrict_projects(
            Project.objects.filter(organization=organization, status=ObjectStatus.ACTIVE)
        )
    ]

    return OrganizationProjectsResponse(projects=projects)


_ORGANIZATION_SCOPE_PREFIX = "organizations:"


def get_organization_features(
    *, org_id: int, user_id: int | None = None
) -> OrganizationFeaturesResponse:
    try:
        organization = Organization.objects.get(id=org_id)
    except Organization.DoesNotExist:
        return OrganizationFeaturesResponse(features=[])

    actor = user_service.get_user(user_id=user_id) if user_id is not None else None

    features_to_check = {
        feature
        for feature in features.all(feature_type=OrganizationFeature, api_expose_only=True).keys()
        if feature.startswith(_ORGANIZATION_SCOPE_PREFIX)
    }

    feature_set: set[str] = set()

    with traces.start_span(name="check batch features", attributes={"sentry.op": "features.check"}):
        batch = features.batch_has(
            list(features_to_check),
            actor=actor,
            organization=organization,
            skip_experiment_exposure=True,
        )

        if batch:
            for name, active in batch.get(f"organization:{organization.id}", {}).items():
                if active:
                    feature_set.add(name[len(_ORGANIZATION_SCOPE_PREFIX) :])
                features_to_check.discard(name)

    with traces.start_span(
        name="check individual features", attributes={"sentry.op": "features.check"}
    ):
        for name in features_to_check:
            if features.has(name, organization, actor=actor, skip_entity=True):
                feature_set.add(name[len(_ORGANIZATION_SCOPE_PREFIX) :])

    return OrganizationFeaturesResponse(features=sorted(feature_set))


class SentryOrganizaionIdsAndSlugs(TypedDict):
    org_ids: list[int]
    org_slugs: list[str]


def get_attributes_for_span(
    *,
    org_id: int,
    project_id: int,
    trace_id: str,
    span_id: str,
) -> SpanAttributesResponse:
    """
    Fetch all attributes for a given span.
    """
    start_datetime = datetime.datetime.fromtimestamp(0, tz=datetime.UTC)
    end_datetime = datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=7)

    start_timestamp_proto = ProtobufTimestamp()
    start_timestamp_proto.FromDatetime(start_datetime)

    end_timestamp_proto = ProtobufTimestamp()
    end_timestamp_proto.FromDatetime(end_datetime)

    trace_item_type = TraceItemType.TRACE_ITEM_TYPE_SPAN

    request_meta = RequestMeta(
        organization_id=org_id,
        cogs_category="events_analytics_platform",
        referrer=Referrer.SEER_RPC.value,
        project_ids=[project_id],
        start_timestamp=start_timestamp_proto,
        end_timestamp=end_timestamp_proto,
        trace_item_type=trace_item_type,
        request_id=str(uuid.uuid4()),
    )

    request = TraceItemDetailsRequest(
        item_id=span_id,
        trace_id=trace_id,
        meta=request_meta,
    )

    response = snuba_rpc.trace_item_details_rpc(request)
    response_dict = MessageToDict(response)

    attributes = convert_rpc_attribute_to_json(
        response_dict.get("attributes", []),
        SupportedTraceItemType.SPANS,
        include_internal=False,
    )

    return SpanAttributesResponse(attributes=[SpanAttribute(**a) for a in attributes])


def has_repo_code_mappings(
    *, organization_id: int, provider: SeerSCMProvider, external_id: str, owner: str, name: str
) -> HasRepoCodeMappingsResponse:
    """
    Validate that a repository exists and belongs to the given organization.

    Args:
        organization_id: The Sentry organization ID
        provider: The SCM provider (e.g., "github", "github_enterprise", w/ or w/o "integrations:" prefix)
        external_id: The repository's external ID in the provider's system
        owner: The repository owner (e.g., "getsentry")
        name: The repository name (e.g., "sentry")
    """
    try:
        repo_projects = get_repo_and_projects(organization_id, provider, external_id, owner, name)
    except (Repository.DoesNotExist, NoProjectsForRepoError):
        return HasRepoCodeMappingsResponse(has_code_mappings=False, project_slug_to_id={})

    project_slug_to_id = dict(
        sorted((project.slug, project.id) for project in repo_projects.projects)
    )
    return HasRepoCodeMappingsResponse(
        has_code_mappings=True, project_slug_to_id=project_slug_to_id
    )


def get_repo_installation_id(
    *,
    organization_id: int,
    provider: str,
    external_id: str,
    owner: str,
    name: str,
) -> GetRepoInstallationIdSuccessResponse | GetRepoInstallationIdErrorResponse:
    """
    Look up a repository and return the external_id of its associated integration (the installation ID).

    Args:
        organization_id: The Sentry organization ID
        provider: The SCM provider (e.g., "github", "github_enterprise")
        external_id: The repository's external ID in the provider's system
        owner: The repository owner (e.g., "getsentry")
        name: The repository name (e.g., "sentry")
    """
    repo, _resolution = Repository.objects.resolve_active_by_reference(
        organization_id=organization_id,
        provider=provider,
        external_id=external_id,
        name=f"{owner}/{name}",
    )

    if not repo:
        return GetRepoInstallationIdErrorResponse(error="repository_not_found")

    try:
        organization = Organization.objects.get_from_cache(id=organization_id)
    except Organization.DoesNotExist:
        return GetRepoInstallationIdErrorResponse(error="organization_not_found")
    if repo.provider not in get_supported_scm_providers(organization):
        logger.warning("seer.scm.unsupported_provider", extra={"provider": repo.provider})
        return GetRepoInstallationIdErrorResponse(error="unsupported_provider")

    if repo.integration_id is None:
        return GetRepoInstallationIdErrorResponse(error="no_integration")

    integration = integration_service.get_integration(integration_id=repo.integration_id)
    if integration is None:
        return GetRepoInstallationIdErrorResponse(error="integration_not_found")

    # GitHub stores the installation ID as the integration's external_id,
    # while GitHub Enterprise stores it in metadata["installation_id"].
    if integration.provider == IntegrationProviderSlug.GITHUB_ENTERPRISE.value:
        installation_id = integration.metadata.get("installation_id")
    elif integration.provider == IntegrationProviderSlug.GITHUB.value:
        installation_id = integration.external_id
    else:
        logger.warning("seer.scm.unsupported_provider", extra={"provider": integration.provider})
        return GetRepoInstallationIdErrorResponse(error="unsupported_provider")

    if not installation_id:
        return GetRepoInstallationIdErrorResponse(error="installation_id_not_found")

    return GetRepoInstallationIdSuccessResponse(
        installation_id=installation_id,
        permissions=integration.metadata.get("permissions"),
    )


def get_project_preferences(*, organization_id: int, project_id: int) -> SeerProjectPreference:
    """Get Seer project preferences for a single project.

    Raises Project.DoesNotExist if the project is not found or doesn't belong to the org.
    """
    project = Project.objects.get_from_cache(id=project_id)
    if project.organization_id != organization_id:
        raise Project.DoesNotExist

    return read_preference_from_sentry_db(project, limit_repos=True)


def deliver_feature_result(
    *,
    organization_id: int,
    feature_id: str,
    run_uuid: str,
    status: FeatureRunStatus,
    result: dict[str, Any] | None = None,
    error: str | None = None,
    prompt_version: str | None = None,
) -> None:
    """Dispatch a feature result from Seer to the registered handler."""
    handler = DELIVERY_HANDLERS.get(feature_id)
    if handler is None:
        logger.warning(
            "seer.feature_delivery.unknown_feature_id",
            extra={"feature_id": feature_id, "run_uuid": run_uuid},
        )
        return

    try:
        parsed_run_uuid = uuid.UUID(run_uuid)
    except (TypeError, ValueError):
        raise ParseError("Invalid run uuid")

    handler(organization_id, parsed_run_uuid, status, result, error, prompt_version)


def get_monitoring_provider_connections(
    *, organization_id: int, user_id: int
) -> MonitoringProviderConnectionsResponse:
    """
    Seer RPC shim for ``OrganizationSeerMonitoringConnectionsEndpoint``. Kept until Seer
    calls the endpoint. It trusts ``user_id``; the endpoint takes the caller from the
    viewer context.
    """
    try:
        organization = Organization.objects.get_from_cache(id=organization_id)
    except Organization.DoesNotExist:
        return MonitoringProviderConnectionsResponse(connections=[])

    if (
        organization_service.check_membership_by_id(
            organization_id=organization_id, user_id=user_id
        )
        is None
    ):
        return MonitoringProviderConnectionsResponse(connections=[])

    return MonitoringProviderConnectionsResponse(
        connections=fetch_monitoring_provider_connections(organization, user_id)
    )


def refresh_org_monitoring_provider_token(
    *, organization_id: int, integration_id: int
) -> RefreshMonitoringProviderTokenSuccessResponse | RefreshMonitoringProviderTokenErrorResponse:
    """
    Seer RPC shim for ``OrganizationSeerMonitoringIntegrationTokenEndpoint``. Kept until
    Seer calls the endpoint.
    """
    return refresh_monitoring_provider_integration_token(
        organization_id=organization_id, integration_id=integration_id
    )


def refresh_monitoring_provider_token(
    *, identity_id: int
) -> RefreshMonitoringProviderTokenSuccessResponse | RefreshMonitoringProviderTokenErrorResponse:
    """
    Seer RPC shim for ``OrganizationSeerMonitoringIdentityTokenEndpoint``. Kept until
    Seer calls the endpoint. Unlike the endpoint, it doesn't bind the identity to a user
    or an organization.
    """
    return refresh_monitoring_provider_identity_token(identity_id)


# Every value below MUST be a function returning a `pydantic.BaseModel` (or
# a union of `BaseModel` subclasses, optionally with `None`). Two complementary
# guards enforce this:
#   1. The `dict[str, SeerRpcMethod]` annotation rejects `dict` /
#      `dict[str, Any]` / generic `Callable` returns at type-check time.
#   2. Wrapping each value with `seer_rpc(...)` triggers the custom mypy plugin
#      (`tools.mypy_helpers.plugin._check_seer_rpc_handler_not_any`) to walk
#      the registered function's return type and reject any `Any`. Without
#      this, `-> Any` would slip past the structural check because `Any` is
#      bidirectionally compatible with everything.
# DEPRECATED: The Sentry<>Seer RPC surface is being removed. Seer now reads
# Sentry data through the public Sentry API via codemode. Do not add new methods
# here; add or extend a public API endpoint instead.
seer_method_registry: dict[str, SeerRpcMethod] = {  # return type must be serialized
    # Common to Seer features
    "get_organization_projects": seer_rpc(get_organization_projects),
    "get_organization_features": seer_rpc(get_organization_features),
    "get_repo_installation_id": seer_rpc(get_repo_installation_id),
    #
    # Autofix
    "get_organization_slug": seer_rpc(get_organization_slug),
    "find_referenced_fix_statements": seer_rpc(find_referenced_fix_statements),
    "get_error_event_details": seer_rpc(get_error_event_details),
    "get_profile_details": seer_rpc(get_profile_details),
    "get_attributes_for_span": seer_rpc(get_attributes_for_span),
    "get_project_preferences": seer_rpc(get_project_preferences),
    #
    # Bug prediction
    "has_repo_code_mappings": seer_rpc(has_repo_code_mappings),
    "get_issues_by_function_name": seer_rpc(by_function_name.fetch_issues),
    "get_issues_related_to_exception_type": seer_rpc(by_error_type.fetch_issues),
    "get_issues_by_raw_query": seer_rpc(by_text_query.fetch_issues),
    "get_latest_issue_event": seer_rpc(utils.get_latest_issue_event),
    #
    # Assisted query
    "get_attribute_names": seer_rpc(get_attribute_names),
    "get_attribute_values_with_substring": seer_rpc(get_attribute_values_with_substring),
    "get_metric_metadata": seer_rpc(get_metric_metadata),
    "get_issue_filter_keys": seer_rpc(get_issue_filter_keys),
    "get_filter_key_values": seer_rpc(get_filter_key_values),
    "get_issues_stats": seer_rpc(get_issues_stats),
    "get_event_filter_keys": seer_rpc(get_event_filter_keys),
    "get_event_filter_key_values": seer_rpc(get_event_filter_key_values),
    #
    # Agent
    "get_transactions_for_project": seer_rpc(rpc_get_transactions_for_project),
    "get_trace_for_transaction": seer_rpc(rpc_get_trace_for_transaction),
    "get_profiles_for_trace": seer_rpc(rpc_get_profiles_for_trace),
    "get_issues_for_transaction": seer_rpc(rpc_get_issues_for_transaction),
    "get_trace_waterfall": seer_rpc(rpc_get_trace_waterfall),
    "get_issue_details": seer_rpc(get_issue_details),
    "get_issue_committers": seer_rpc(get_issue_committers),
    "get_issue_ownership": seer_rpc(get_issue_ownership),
    "get_team_members": seer_rpc(get_team_members),
    "get_project_members": seer_rpc(get_project_members),
    "get_group_assignees": seer_rpc(get_group_assignees),
    "get_event_details": seer_rpc(get_event_details),
    "get_profile_flamegraph": seer_rpc(rpc_get_profile_flamegraph),
    "execute_table_query": seer_rpc(execute_table_query),
    "execute_timeseries_query": seer_rpc(execute_timeseries_query),
    "execute_trace_table_query": seer_rpc(execute_trace_table_query),
    "execute_issues_query": seer_rpc(execute_issues_query),
    "get_repository_definition": seer_rpc(get_repository_definition),
    "call_on_completion_hook": seer_rpc(call_on_completion_hook),
    "deliver_feature_result": seer_rpc(deliver_feature_result),
    "get_log_attributes_for_trace": seer_rpc(get_log_attributes_for_trace),
    "get_metric_attributes_for_trace": seer_rpc(get_metric_attributes_for_trace),
    "get_baseline_tag_distribution": seer_rpc(get_baseline_tag_distribution),
    "get_commit_author": seer_rpc(get_commit_author),
    #
    # Replays
    "get_replay_summary_logs": seer_rpc(rpc_get_replay_summary_logs),
    "get_replay_metadata": seer_rpc(get_replay_metadata),
    #
    # Issue Detection
    "create_issue_occurrence": seer_rpc(create_issue_occurrence),
    #
    # PR metrics (judge path)
    "update_pr_metrics": seer_rpc(update_pr_metrics),
    #
    # PR created (attribution + run link)
    "notify_seer_pr_created": seer_rpc(notify_seer_pr_created),
    #
    # Monitoring provider tokens (MCP)
    "get_monitoring_provider_connections": seer_rpc(get_monitoring_provider_connections),
    "refresh_monitoring_provider_token": seer_rpc(refresh_monitoring_provider_token),
    "refresh_org_monitoring_provider_token": seer_rpc(refresh_org_monitoring_provider_token),
}


class ServiceAccountScope(Enum):
    """How a method stays inside a service account's projects.

    Every call made for a service account runs with the account's access bound (see
    ``sentry.seer.public_caller``), and its ``org_id`` must be the account's org.
    """

    # The method narrows its reads through the ``public_caller`` helpers, or reads and
    # writes nothing project-scoped (org metadata, repositories, Seer run callbacks).
    BOUND = "bound"
    # Keyed by issue or event: a result outside the account's projects becomes ``None``.
    ISSUE = "issue"
    # Keyed by ``project_id``: the project must be one the account can access.
    PROJECT = "project"
    # Reads across projects without scoping, or acts for a user: refused.
    DENIED = "denied"


# Every method in ``seer_method_registry`` MUST be listed here; a test enforces it, so a
# new method has to decide how it scopes before a service account can reach it.
service_account_method_scopes: dict[str, ServiceAccountScope] = {
    **dict.fromkeys(
        (
            "get_organization_projects",
            "get_organization_features",
            "get_organization_slug",
            "get_repo_installation_id",
            "has_repo_code_mappings",
            "get_repository_definition",
            "get_commit_author",
            "get_issues_by_function_name",
            "get_issues_related_to_exception_type",
            "get_issues_by_raw_query",
            "get_latest_issue_event",
            "get_attribute_names",
            "get_attribute_values_with_substring",
            "get_metric_metadata",
            "get_issue_filter_keys",
            "get_filter_key_values",
            "get_issues_stats",
            "get_event_filter_keys",
            "get_event_filter_key_values",
            "get_trace_waterfall",
            "get_team_members",
            "get_profile_flamegraph",
            "execute_table_query",
            "execute_timeseries_query",
            "execute_trace_table_query",
            "execute_issues_query",
            "get_log_attributes_for_trace",
            "get_metric_attributes_for_trace",
            "get_baseline_tag_distribution",
            "get_replay_metadata",
            "call_on_completion_hook",
            "deliver_feature_result",
            "notify_seer_pr_created",
            "update_pr_metrics",
        ),
        ServiceAccountScope.BOUND,
    ),
    **dict.fromkeys(ISSUE_SCOPED_METHODS, ServiceAccountScope.ISSUE),
    **dict.fromkeys(
        (
            "get_error_event_details",
            "get_profile_details",
            "get_attributes_for_span",
            "get_project_preferences",
            "get_transactions_for_project",
            "get_trace_for_transaction",
            "get_profiles_for_trace",
            "get_issues_for_transaction",
            "get_project_members",
            "get_replay_summary_logs",
        ),
        ServiceAccountScope.PROJECT,
    ),
    **dict.fromkeys(
        (
            # Writes to ``detected_issue.project_id`` when set, not the checked ``project_id``.
            "create_issue_occurrence",
            "find_referenced_fix_statements",
            "get_group_assignees",
            "get_monitoring_provider_connections",
            "refresh_monitoring_provider_token",
            "refresh_org_monitoring_provider_token",
        ),
        ServiceAccountScope.DENIED,
    ),
}


def generate_request_signature(url_path: str, body: bytes) -> str:
    """
    Generate a signature for the request body
    with the first shared secret. If there are other
    shared secrets in the list they are only to be used
    for verfication during key rotation.
    """
    if not settings.SEER_RPC_SHARED_SECRET:
        raise RpcAuthenticationSetupException("Cannot sign RPC requests without RPC_SHARED_SECRET")

    signature_input = body
    secret = settings.SEER_RPC_SHARED_SECRET[0]
    signature = hmac.new(secret.encode("utf-8"), signature_input, hashlib.sha256).hexdigest()
    return f"rpc0:{signature}"
