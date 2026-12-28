from django.db.models import Q, QuerySet
from django.db.models.query import EmptyQuerySet
from rest_framework.exceptions import AuthenticationFailed, ParseError, PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, cell_silo_endpoint
from sentry.api.bases.project import ProjectPermission
from sentry.api.exceptions import SsoRequired
from sentry.api.helpers.deprecation import deprecated
from sentry.api.helpers.token_sso import get_token_sso_error, has_token_sso_rules
from sentry.api.paginator import DateTimePaginator
from sentry.api.serializers import ProjectWithOrganizationSerializer, serialize
from sentry.auth import access
from sentry.auth.principal import has_user, is_owned_by_acting_user, require_user
from sentry.auth.superuser import is_active_superuser
from sentry.constants import CELL_API_DEPRECATION_DATE, ObjectStatus
from sentry.db.models.query import in_iexact
from sentry.models.authproviderreplica import AuthProviderReplica
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectplatform import ProjectPlatform
from sentry.organizations.services.organization import organization_service
from sentry.search.utils import tokenize_query
from sentry.seer.agent_token import is_agent_auth
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.utils import auth


@cell_silo_endpoint
class ProjectIndexEndpoint(Endpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ProjectPermission,)

    @staticmethod
    def _uses_browser_session(request: Request) -> bool:
        return (
            request.user.is_authenticated
            and not request.auth
            and not auth.is_user_signed_request(request)
            and not auth.is_user_from_viewer_context(request)
        )

    @staticmethod
    def _get_organizations_with_sso(user_id: int) -> QuerySet[Organization]:
        return Organization.objects.filter(
            member_set__user_id=user_id,
            id__in=AuthProviderReplica.objects.values("organization_id"),
        )

    def _get_token_sso_errors(self, request: Request) -> dict[int, SsoRequired]:
        """Why SSO rules reject the token, by organization ID."""
        if not has_token_sso_rules():
            return {}

        user_id = require_user(request).id
        errors = {}
        for organization in self._get_organizations_with_sso(user_id).order_by("id"):
            context = organization_service.get_access_context(
                organization_id=organization.id, user_id=user_id
            )
            if context is None:
                continue
            error = get_token_sso_error(request.auth, context)
            if error is not None:
                errors[organization.id] = error
        return errors

    def _get_organizations_needing_sso(self, request: Request) -> list[Organization]:
        user = require_user(request)
        needs_sso = []
        for organization in self._get_organizations_with_sso(user.id):
            org_access = access.from_user(user, organization)
            if org_access.requires_sso and not (
                org_access.sso_is_valid and auth.has_completed_sso(request, organization.id)
            ):
                needs_sso.append(organization)
        return needs_sso

    @deprecated(CELL_API_DEPRECATION_DATE, suggested_api="sentry-api-0-organization-projects")
    def get(self, request: Request) -> Response:
        """
        List your Projects
        ``````````````````

        Return a list of projects available to the authenticated
        session in a region.

        :auth: required
        """
        queryset = Project.objects.select_related("organization").distinct()

        status = request.GET.get("status", "active")
        if status == "active":
            queryset = queryset.filter(status=ObjectStatus.ACTIVE)
        elif status == "deleted":
            queryset = queryset.exclude(status=ObjectStatus.ACTIVE)
        elif status:
            queryset = queryset.none()

        if is_agent_auth(request.auth):
            if request.auth.organization_id is None or request.auth.user_id is None:
                raise PermissionDenied
            else:
                org_context = organization_service.get_access_context(
                    organization_id=request.auth.organization_id,
                    user_id=request.auth.user_id,
                    include_resource_ids=False,
                )
                if org_context is None:
                    queryset = queryset.none()
                else:
                    agent_access = access.from_rpc_auth(request.auth, org_context)
                    queryset = queryset.filter(organization_id=request.auth.organization_id)
                    if not agent_access.has_global_access:
                        queryset = queryset.filter(id__in=agent_access.accessible_project_ids)
        elif request.auth and not has_user(request.user):
            if request.auth.project_id:
                queryset = queryset.filter(id=request.auth.project_id)
            elif request.auth.organization_id is not None:
                queryset = queryset.filter(organization_id=request.auth.organization_id)
                # A service account without open membership reaches only its linked projects.
                token_access = access.from_auth(
                    request.auth,
                    Organization.objects.get_from_cache(id=request.auth.organization_id),
                )
                if not token_access.has_global_access:
                    queryset = queryset.filter(id__in=token_access.accessible_project_ids)
            else:
                queryset = queryset.none()
        elif not (is_active_superuser(request) and request.GET.get("show") == "all"):
            if request.user.is_authenticated and request.user.is_sentry_app:
                queryset = SentryAppInstallation.objects.get_projects(request.auth)
                if isinstance(queryset, EmptyQuerySet):
                    raise AuthenticationFailed("Token not found")
            else:
                queryset = queryset.filter(
                    is_owned_by_acting_user(request.user, "teams__organizationmember__user_id")
                )

            org_id_filter = request.GET.get("organizationId", None)
            if org_id_filter:
                queryset = queryset.filter(organization_id=org_id_filter)

            if self._uses_browser_session(request):
                needs_sso = self._get_organizations_needing_sso(request)
                for organization in needs_sso:
                    if str(organization.id) == org_id_filter:
                        raise SsoRequired(organization=organization, request=request)
                queryset = queryset.exclude(organization__in=needs_sso)
            elif request.auth and not request.user.is_sentry_app:
                rejections = self._get_token_sso_errors(request)
                queryset = queryset.exclude(organization_id__in=rejections)
                hidden = [
                    error
                    for organization_id, error in rejections.items()
                    if org_id_filter in (None, "", str(organization_id))
                ]
                # An empty list would hide why the token can't see anything.
                if hidden and not queryset.exists():
                    raise hidden[0]

        query = request.GET.get("query")
        if query:
            tokens = tokenize_query(query)
            for key, value in tokens.items():
                if key == "query":
                    value_s = " ".join(value)
                    queryset = queryset.filter(
                        Q(name__icontains=value_s) | Q(slug__icontains=value_s)
                    )
                elif key == "slug":
                    queryset = queryset.filter(in_iexact("slug", value))
                elif key == "name":
                    queryset = queryset.filter(in_iexact("name", value))
                elif key == "platform":
                    queryset = queryset.filter(
                        id__in=ProjectPlatform.objects.filter(platform__in=value).values(
                            "project_id"
                        )
                    )
                elif key == "dsn":
                    queryset = queryset.filter(key_set__public_key__in=value)
                elif key == "id":
                    valid_ids = []
                    for v in value:
                        try:
                            valid_ids.append(int(v))
                        except (ValueError, TypeError):
                            raise ParseError(detail=f"Invalid project ID: {v}")
                    queryset = queryset.filter(id__in=valid_ids)
                else:
                    queryset = queryset.none()

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by="-date_added",
            on_results=lambda x: serialize(x, request.user, ProjectWithOrganizationSerializer()),
            paginator_cls=DateTimePaginator,
        )
