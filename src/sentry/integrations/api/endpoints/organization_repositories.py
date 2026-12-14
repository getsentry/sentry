from django.db.models import F, Q
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import (
    OrganizationEndpoint,
    OrganizationIntegrationsLoosePermission,
)
from sentry.api.client_kind import ClientKind, get_client_kind
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.repository import (
    RepositorySerializer,
    RepositorySerializerResponse,
)
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization
from sentry.models.repository import Repository
from sentry.plugins.base import bindings
from sentry.ratelimits.config import SENTRY_RATELIMITER_GROUP_DEFAULTS, RateLimitConfig
from sentry.seer.scm_connect import mark_no_scm_integration

SORT_NAME = "name"
SORT_LAST_PUSH = "-last_push"


@extend_schema(tags=["Organizations"])
@cell_silo_endpoint
class OrganizationRepositoriesEndpoint(OrganizationEndpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PRIVATE,
    }
    project_scope = {"GET": "org-metadata"}
    permission_classes = (OrganizationIntegrationsLoosePermission,)
    rate_limits = RateLimitConfig(
        group="CLI", limit_overrides={"POST": SENTRY_RATELIMITER_GROUP_DEFAULTS["default"]}
    )

    @extend_schema(
        operation_id="listOrganizationRepos",
        summary="List an Organization's Repositories",
        description="Return a list of version control repositories for a given organization.",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="query",
                location="query",
                required=False,
                type=str,
                description="Filter repositories by name.",
            ),
            OpenApiParameter(
                name="status",
                location="query",
                required=False,
                type=str,
                enum=["active", "deleted"],
                description="Filter repositories by status. Defaults to `active`.",
            ),
            OpenApiParameter(
                name="integration_id",
                location="query",
                required=False,
                type=str,
                description="Filter repositories by integration ID.",
            ),
            OpenApiParameter(
                name="expand",
                location="query",
                required=False,
                type=str,
                many=True,
                description="Optional repository fields to expand: `settings`, or `projects` for the projects linked to each repository that you can access.",
            ),
            OpenApiParameter(
                name="sort",
                location="query",
                required=False,
                type=str,
                enum=[SORT_NAME, SORT_LAST_PUSH],
                description="Sort order. Defaults to `name`. `-last_push` puts the most recently pushed repositories first, and those with no known push last, by name.",
            ),
            CursorQueryParam,
            OpenApiParameter(
                "per_page",
                type=int,
                description="The maximum number of repositories to return per page (1–100).",
            ),
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListOrganizationRepositoriesResponse", list[RepositorySerializerResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=[
            OpenApiExample(
                "Organization Repositories",
                value=[
                    {
                        "dateCreated": "2018-11-06T21:19:58.536Z",
                        "id": "3",
                        "name": "sentry/sentry",
                    }
                ],
                status_codes=["200"],
                response_only=True,
            ),
        ],
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[RepositorySerializerResponse]] | Response[DetailResponse]:
        sort = request.GET.get("sort", SORT_NAME)
        if sort not in (SORT_NAME, SORT_LAST_PUSH):
            return Response(
                {"detail": f"Invalid sort. Use `{SORT_NAME}` or `{SORT_LAST_PUSH}`."}, status=400
            )

        queryset = Repository.objects.filter(organization_id=organization.id)

        integration_id = request.GET.get("integration_id", None)
        if integration_id:
            queryset = queryset.filter(integration_id=integration_id)

        status = request.GET.get("status", "active")
        query = request.GET.get("query")
        expand = request.GET.getlist("expand", [])

        if query:
            queryset = queryset.filter(Q(name__icontains=query))
        if status == "active":
            queryset = queryset.filter(status=ObjectStatus.ACTIVE)
        elif status == "deleted":
            queryset = queryset.exclude(status=ObjectStatus.ACTIVE)
        elif status:
            queryset = queryset.none()

        if get_client_kind(request) == ClientKind.SEER:
            queryset = queryset.filter(integration_id__isnull=False)

        visible_project_ids: set[int] = set()
        if "projects" in expand:
            visible_project_ids = {
                project.id
                for project in self.get_projects(request, organization, include_all_accessible=True)
            }

        if sort == SORT_LAST_PUSH:
            queryset = queryset.order_by(F("last_pushed_at").desc(nulls_last=True), "name", "id")
        else:
            queryset = queryset.order_by("name")

        response = self.paginate(
            request=request,
            queryset=queryset,
            on_results=lambda x: serialize(
                x,
                request.user,
                RepositorySerializer(expand=expand, visible_project_ids=visible_project_ids),
            ),
            paginator_cls=OffsetPaginator,
            count_hits=True,
        )
        return mark_no_scm_integration(request, response, organization)

    def post(self, request: Request, organization: Organization) -> Response:
        if not request.user.is_authenticated:
            return Response(status=401)
        provider_id = request.data.get("provider")

        if not isinstance(provider_id, str) or not provider_id.startswith("integrations:"):
            return Response({"error_type": "validation"}, status=400)

        try:
            provider_cls = bindings.get("integration-repository.provider").get(provider_id)
        except KeyError:
            return Response({"error_type": "validation"}, status=400)
        provider = provider_cls(id=provider_id)
        return provider.dispatch(request, organization)
