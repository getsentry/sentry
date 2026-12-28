from __future__ import annotations

from typing import Any, TypedDict

from django.db.models import Q
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.auth.principal import acting_user_id
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.endpoints.organization_sessions import has_sessions_v2
from sentry.sessions_v2.health_markers import (
    DEFAULT_HEALTH_MARKER_IDS,
    DEFAULT_HEALTH_MARKERS,
    HealthMarkerSerializer,
    serialize_classifier_markers,
    serialize_default_marker,
)
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.sessions_rpc import Sessions
from sentry.utils.cursors import Cursor

# Most saved markers an organization can have.
MAX_HEALTH_MARKERS = 100


class HealthMarkerPermission(OrganizationPermission):
    # Members have org:read. Writes to a project's marker also need access to that project,
    # and changing someone else's marker needs org:write (checked in the handlers).
    scope_map = {
        "GET": ["org:read", "org:write", "org:admin"],
        "POST": ["org:read", "org:write", "org:admin"],
        "PUT": ["org:read", "org:write", "org:admin"],
        "DELETE": ["org:read", "org:write", "org:admin"],
    }


class HealthMarkerData(TypedDict, total=False):
    name: str
    query: str
    kind: str
    project: Project | None


class HealthMarkerRequestSerializer(serializers.Serializer[HealthMarker]):
    name = serializers.CharField(max_length=256)
    query = serializers.CharField(max_length=10_000)
    kind = serializers.ChoiceField(
        choices=HealthMarkerKind.choices, required=False, default=HealthMarkerKind.SESSION
    )
    projectId = serializers.IntegerField(required=False, allow_null=True, source="project")

    # DRF names field validators after the field, not its source.
    def validate_projectId(self, value: int | None) -> Project | None:
        if value is None:
            return None
        organization: Organization = self.context["organization"]
        project = Project.objects.filter(id=value, organization_id=organization.id).get_or_none()
        if project is None or not self.context["access"].has_project_access(project):
            raise serializers.ValidationError("You don't have access to this project.")
        return project

    def validate(self, attrs: HealthMarkerData) -> HealthMarkerData:
        if "query" not in attrs and "kind" not in attrs:
            return attrs
        instance = self.instance
        organization: Organization = self.context["organization"]
        kind = attrs.get("kind") or (instance.kind if instance else HealthMarkerKind.SESSION)
        query = attrs["query"] if "query" in attrs else (instance.query if instance else "")
        if "project" in attrs:
            project = attrs["project"]
        else:
            project = instance.project if instance else None
        # An organization-wide marker is checked against any one project: resolving only
        # needs the dataset's attributes, not the project's data.
        projects = (
            [project]
            if project is not None
            else list(Project.objects.filter(organization_id=organization.id)[:1])
        )
        try:
            validate_marker_query(organization, projects, kind, query)
        except InvalidSearchQuery as error:
            raise serializers.ValidationError({"query": [str(error)]})
        return attrs


def validate_marker_query(
    organization: Organization, projects: list[Project], kind: str, query: str
) -> None:
    """Resolve the query against its dataset without running it. Raises InvalidSearchQuery."""
    params = SnubaParams(projects=projects, organization=organization)
    config = SearchResolverConfig(auto_fields=False)
    resolver = (
        EnrichmentAttributes.get_resolver(params, config)
        if kind == HealthMarkerKind.CONVERSATION
        else Sessions.get_resolver(params, config)
    )
    resolver.resolve_query(query)


def _page(request: Request) -> int:
    """The page of the OffsetPaginator cursor, whose offset is the page number."""
    try:
        return Cursor.from_string(request.GET.get("cursor") or "0:0:0").offset
    except ValueError:
        return 0


class _HealthMarkerEndpointBase(OrganizationEndpoint):
    owner = ApiOwner.TELEMETRY_EXPERIENCE
    permission_classes = (HealthMarkerPermission,)

    def _visible(self, request: Request, organization: Organization) -> Q:
        projects = self.get_projects(request, organization)
        return Q(project__isnull=True) | Q(project__in=projects)


@cell_silo_endpoint
class OrganizationHealthMarkersEndpoint(_HealthMarkerEndpointBase):
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
        "POST": ApiPublishStatus.EXPERIMENTAL,
    }

    def get(self, request: Request, organization: Organization) -> Response:
        """The platform's default health markers, then the organization's, oldest first, then
        one per enabled classifier of the selected projects (`source: classifier`, read-only).

        Organization-wide markers and those of the selected projects are returned.
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        queryset = HealthMarker.objects.filter(organization_id=organization.id).filter(
            self._visible(request, organization)
        )

        projects = self.get_projects(request, organization)

        def on_results(markers: list[HealthMarker]) -> list[Any]:
            saved = serialize(markers, request.user, serializer=HealthMarkerSerializer())
            # The defaults lead the first page only, and its classifiers close it.
            if _page(request) > 0:
                return saved
            return [
                *(serialize_default_marker(marker) for marker in DEFAULT_HEALTH_MARKERS),
                *saved,
                *serialize_classifier_markers([project.id for project in projects]),
            ]

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=("date_added", "id"),
            paginator_cls=OffsetPaginator,
            on_results=on_results,
            default_per_page=MAX_HEALTH_MARKERS,
            max_per_page=MAX_HEALTH_MARKERS,
        )

    def post(self, request: Request, organization: Organization) -> Response:
        """Save a health marker: a name, and a query over sessions (or conversation
        classifier results, for `kind: conversation`), optionally for one project."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = HealthMarkerRequestSerializer(
            data=request.data,
            context={"organization": organization, "access": request.access},
        )
        serializer.is_valid(raise_exception=True)
        if HealthMarker.objects.filter(organization_id=organization.id).count() >= (
            MAX_HEALTH_MARKERS
        ):
            return Response(
                {"detail": f"An organization can have at most {MAX_HEALTH_MARKERS} markers."},
                status=400,
            )
        data = serializer.validated_data
        marker = HealthMarker.objects.create(
            organization=organization,
            project=data.get("project"),
            name=data["name"],
            query=data["query"],
            kind=data.get("kind", HealthMarkerKind.SESSION),
            created_by_id=acting_user_id(request.user),
        )
        return Response(
            serialize(marker, request.user, serializer=HealthMarkerSerializer()), status=201
        )


@cell_silo_endpoint
class OrganizationHealthMarkerDetailsEndpoint(_HealthMarkerEndpointBase):
    publish_status = {
        "PUT": ApiPublishStatus.EXPERIMENTAL,
        "DELETE": ApiPublishStatus.EXPERIMENTAL,
    }

    def _get_marker(
        self, request: Request, organization: Organization, marker_id: str
    ) -> HealthMarker | Response:
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        if marker_id in DEFAULT_HEALTH_MARKER_IDS:
            return Response({"detail": "Default health markers can't be changed."}, status=400)
        if not marker_id.isdigit():
            return Response(status=404)
        marker = (
            HealthMarker.objects.filter(organization_id=organization.id, id=int(marker_id))
            .filter(self._visible(request, organization))
            .select_related("project")
            .get_or_none()
        )
        if marker is None:
            return Response(status=404)
        if marker.project is not None and not request.access.has_project_access(marker.project):
            return Response(status=403)
        if marker.created_by_id != acting_user_id(request.user) and not request.access.has_scope(
            "org:write"
        ):
            return Response(
                {"detail": "Only its creator or an organization manager can change this marker."},
                status=403,
            )
        return marker

    def put(self, request: Request, organization: Organization, marker_id: str) -> Response:
        """Change a saved marker's name, query, kind or project. Fields left out are kept."""
        marker = self._get_marker(request, organization, marker_id)
        if isinstance(marker, Response):
            return marker
        serializer = HealthMarkerRequestSerializer(
            instance=marker,
            data=request.data,
            partial=True,
            context={"organization": organization, "access": request.access},
        )
        serializer.is_valid(raise_exception=True)
        data: dict[str, Any] = dict(serializer.validated_data)
        for field in ("name", "query", "kind", "project"):
            if field in data:
                setattr(marker, field, data[field])
        marker.save()
        return Response(serialize(marker, request.user, serializer=HealthMarkerSerializer()))

    def delete(self, request: Request, organization: Organization, marker_id: str) -> Response:
        """Delete a saved marker."""
        marker = self._get_marker(request, organization, marker_id)
        if isinstance(marker, Response):
            return marker
        marker.delete()
        return Response(status=204)
