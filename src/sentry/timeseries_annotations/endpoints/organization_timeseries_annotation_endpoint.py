from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import OrgAuthTokenAuthentication, UserAuthTokenAuthentication
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ConflictError, ResourceDoesNotExist
from sentry.api.paginator import SequencePaginator
from sentry.api.serializers import serialize
from sentry.api.utils import get_date_range_from_params
from sentry.auth.principal import resolve_actor
from sentry.db.models.manager.base_query_set import BaseQuerySet
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcUserOrganizationContext,
)
from sentry.timeseries_annotations.endpoints.authentication import (
    FiretowerRpcSignatureAuthentication,
)
from sentry.timeseries_annotations.endpoints.serializers import (
    TimeseriesAnnotationPostSerializer,
    TimeseriesAnnotationPutSerializer,
    TimeseriesAnnotationSerializer,
)
from sentry.timeseries_annotations.models import (
    AnnotationScope,
    AnnotationType,
    IntervalType,
    Severity,
    TimeseriesAnnotation,
)
from sentry.timeseries_annotations.producers.sdk_config_change import (
    sdk_config_change_as_annotations,
)
from sentry.timeseries_annotations.rarity import annotation_type_counts
from sentry.timeseries_annotations.service import (
    TimeseriesAnnotationData,
    bulk_close_region_outage_annotations,
    bulk_create_region_outage_annotations,
    create_timeseries_annotation,
    update_timeseries_annotation,
)
from sentry.viewer_context import ActorId, ActorType

OUTAGE_PRODUCER_LABEL = "firetower"

logger = logging.getLogger(__name__)


def _is_firetower(request: Request) -> bool:
    return bool(
        request.auth
        and isinstance(request.successful_authenticator, FiretowerRpcSignatureAuthentication)
    )


class TimeseriesAnnotationPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:read", "org:write", "org:admin"],
        "POST": ["org:write", "org:admin"],
        "PUT": ["org:write", "org:admin"],
    }

    def has_permission(self, request: Request, view: APIView) -> bool:
        if _is_firetower(request):
            return True
        return super().has_permission(request, view)

    def has_object_permission(
        self,
        request: Request,
        view: APIView,
        organization: Organization | RpcOrganization | RpcUserOrganizationContext,
    ) -> bool:
        if _is_firetower(request):
            return True
        return super().has_object_permission(request, view, organization)


@extend_schema(tags=["Timeseries Annotations"])
@cell_silo_endpoint
class OrganizationTimeseriesAnnotationEndpoint(OrganizationEndpoint):
    owner = ApiOwner.DATA_BROWSING
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
        "POST": ApiPublishStatus.EXPERIMENTAL,
        "PUT": ApiPublishStatus.EXPERIMENTAL,
    }
    authentication_classes = (
        FiretowerRpcSignatureAuthentication,
        UserAuthTokenAuthentication,
        OrgAuthTokenAuthentication,
        SessionAuthentication,
    )
    permission_classes = (TimeseriesAnnotationPermission,)

    def get(self, request: Request, organization: Organization) -> Response:
        """
        List an organization's timeseries annotations overlapping a time window
        """
        if not features.has(
            "organizations:timeseries-annotations", organization, actor=request.user
        ):
            raise ResourceDoesNotExist

        start, end = get_date_range_from_params(request.GET)

        # Scope project-level annotations to projects the caller can access; org-wide
        # annotations (null project) apply to every chart. Unconditional: with no access the
        # caller still sees org-wide rows, never another project's.
        projects = self.get_projects(request, organization)
        project_ids = [p.id for p in projects]
        environments = self.get_environments(request, organization)
        environment_ids = {e.id for e in environments}

        scopes = _parse_labels(request.GET.getlist("scope"), AnnotationScope, "scope")
        types = _parse_labels(
            request.GET.getlist("annotationType"), AnnotationType, "annotationType"
        )
        severities = _parse_labels(request.GET.getlist("severity"), Severity, "severity")

        queryset = (
            TimeseriesAnnotation.objects.within_retention(organization)
            .filter(organization_id=organization.id)
            .filter(_window_overlap(start, end))
            .filter(Q(project_id__in=project_ids) | Q(project_id__isnull=True))
        )
        # Environment-level annotations are scoped like projects: a request filtering by
        # environment still sees org-wide (null environment) rows, never another env's.
        if environment_ids:
            queryset = queryset.filter(
                Q(environment_id__in=environment_ids) | Q(environment_id__isnull=True)
            )
        if scopes:
            queryset = queryset.filter(scope__in=scopes)
        if types:
            queryset = queryset.filter(annotation_type__in=types)
        if severities:
            queryset = queryset.filter(severity__in=severities)

        annotations: list[TimeseriesAnnotation] = list(queryset)
        if features.has(
            "organizations:timeseries-annotations-usecase-sdk-config-experimental",
            organization,
            actor=request.user,
        ):
            annotations += self._sdk_config_annotations(
                organization, projects, start, end, environment_ids, scopes, types, severities
            )

        # Order stored and derived (unsaved) annotations together by start time, id as a stable
        # tiebreaker. The paginator scores by list position so equal-timestamp rows never fall
        # back to comparing model instances (which aren't orderable).
        annotations.sort(key=lambda a: (a.start_timestamp, a.id))

        # Rarity is computed in context of retention period, hardcoded to max 90d.
        counts, window_days = annotation_type_counts(organization)
        return self.paginate(
            request=request,
            paginator=SequencePaginator(list(enumerate(annotations))),
            on_results=lambda rows: serialize(
                rows,
                request.user,
                TimeseriesAnnotationSerializer(),
                rarity_counts=counts,
                rarity_window_days=window_days,
            ),
        )

    def _sdk_config_annotations(
        self,
        organization: Organization,
        projects: list[Project],
        start: datetime,
        end: datetime,
        environment_ids: set[int],
        scopes: list[int],
        types: list[int],
        severities: list[int],
    ) -> list[TimeseriesAnnotation]:
        """Derive SDK-config-change annotations live from the metric; never persisted.

        Best-effort: a metrics-read failure must never break the list. The derived rows are
        filtered by the same request criteria the stored queryset applies.
        """
        try:
            derived = sdk_config_change_as_annotations(organization, projects, start, end)
        except Exception:
            logger.exception("timeseries_annotations.sdk_config_producer_failed")
            return []
        return [
            a
            for a in derived
            # Mirror the stored queryset's env scoping: an environment filter still keeps
            # org-wide (null environment) rows, exactly as `_env_id__in | _env_id__isnull`.
            if (
                not environment_ids
                or a.environment_id in environment_ids
                or a.environment_id is None
            )
            and (not scopes or a.scope in scopes)
            and (not types or a.annotation_type in types)
            and (not severities or a.severity in severities)
        ]

    def post(self, request: Request, organization: Organization) -> Response:
        """
        Create a timeseries annotation
        """
        if not features.has(
            "organizations:timeseries-annotations", organization, actor=request.user
        ):
            raise ResourceDoesNotExist

        serializer = TimeseriesAnnotationPostSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data

        if _is_firetower(request):
            return self._create_region_outage(request, organization, data)

        if data["annotationType"] == AnnotationType.SENTRY_OUTAGE:
            return Response(
                {"detail": "sentry_outage annotations cannot be created through this endpoint"},
                status=400,
            )

        project_id = data.get("projectId")
        if project_id is not None:
            # Trust get_projects, not the body: a project the caller can't reach raises 403.
            self.get_projects(request, organization, project_ids={project_id})

        end = data.get("endTimestamp")
        annotation = create_timeseries_annotation(
            TimeseriesAnnotationData(
                organization_id=organization.id,
                project_id=project_id,
                annotation_type=data["annotationType"],
                title=data["title"],
                description=data["description"],
                start_timestamp=data["startTimestamp"],
                end_timestamp=end,
                interval_type=data["intervalType"],
                scope=data["scope"],
                severity=data["severity"],
                pinned=data["pinned"],
                tags=data.get("tags"),
                created_by=_creating_actor(request),
            )
        )
        return Response(
            serialize(annotation, request.user, TimeseriesAnnotationSerializer()), status=201
        )

    def _create_region_outage(
        self, request: Request, organization: Organization, data: dict[str, Any]
    ) -> Response:
        """Fan one Firetower outage out to every active org in the region."""
        if not features.has(
            "organizations:timeseries-annotations-usecase-outage", organization, actor=None
        ):
            raise ResourceDoesNotExist

        if data["annotationType"] != AnnotationType.SENTRY_OUTAGE:
            return Response(
                {"detail": "Firetower may only create sentry_outage annotations"}, status=400
            )

        created = bulk_create_region_outage_annotations(
            TimeseriesAnnotationData(
                organization_id=organization.id,  # ignored by the bulk writer; it fans out
                annotation_type=AnnotationType.SENTRY_OUTAGE,
                title=data["title"],
                description=data["description"],
                start_timestamp=data["startTimestamp"],
                end_timestamp=data.get("endTimestamp"),
                interval_type=data["intervalType"],
                scope=data["scope"],
                severity=data["severity"],
                tags=data.get("tags"),
                created_by_label=OUTAGE_PRODUCER_LABEL,
            )
        )
        return Response({"created": created}, status=201)

    def _close_region_outage(self, organization: Organization, data: dict[str, Any]) -> Response:
        """Close every org's open outage row for one incident, selected by its tags."""
        if not features.has(
            "organizations:timeseries-annotations-usecase-outage", organization, actor=None
        ):
            raise ResourceDoesNotExist

        incident_tags = data["filters"].get("tags")
        end_timestamp = data.get("endTimestamp")
        if not incident_tags or end_timestamp is None:
            return Response(
                {"detail": "closing an outage requires filters.tags and endTimestamp"},
                status=400,
            )

        closed = bulk_close_region_outage_annotations(
            incident_tags=incident_tags,
            end_timestamp=end_timestamp,
            updated_by_label=OUTAGE_PRODUCER_LABEL,
        )
        return Response({"closed": closed})

    def put(self, request: Request, organization: Organization) -> Response:
        """
        Update one range annotation selected by id and/or tags.
        """
        if not features.has(
            "organizations:timeseries-annotations", organization, actor=request.user
        ):
            raise ResourceDoesNotExist

        serializer = TimeseriesAnnotationPutSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data

        if _is_firetower(request):
            return self._close_region_outage(organization, data)

        queryset = self._accessible_ranges(request, organization)
        filters = data["filters"]
        if "id" in filters:
            queryset = queryset.filter(id=filters["id"])
        if "tags" in filters:
            queryset = queryset.filter(tags__contains=filters["tags"])

        matches = list(queryset[:2])
        if not matches:
            raise ResourceDoesNotExist
        if len(matches) > 1:
            raise ConflictError(detail="filters matched more than one annotation")

        try:
            annotation = update_timeseries_annotation(
                matches[0],
                updated_by=_creating_actor(request),
                title=data.get("title"),
                description=data.get("description"),
                severity=data.get("severity"),
                end_timestamp=data.get("endTimestamp"),
                set_end_timestamp="endTimestamp" in data,
            )
        except ValueError:
            return Response(
                {"detail": "endTimestamp must be at or after startTimestamp"}, status=400
            )
        return Response(serialize(annotation, request.user, TimeseriesAnnotationSerializer()))

    def _accessible_ranges(
        self, request: Request, organization: Organization
    ) -> BaseQuerySet[TimeseriesAnnotation]:
        # A caller may select by id or tags, but must not update a project they cannot see.
        # Org-wide rows stay visible, as on GET.
        project_ids = [project.id for project in self.get_projects(request, organization)]
        return (
            TimeseriesAnnotation.objects.within_retention(organization)
            .filter(organization_id=organization.id, interval_type=IntervalType.RANGE)
            .filter(Q(project_id__in=project_ids) | Q(project_id__isnull=True))
        )


def _creating_actor(request: Request) -> ActorId | None:
    """The user or service account behind the request, as a stored-creator reference."""
    actor = resolve_actor(request.user, request.auth)
    if actor is None:
        return None
    if actor.type in (ActorType.USER, ActorType.AGENT):
        return ActorId(ActorType.USER, actor.user_id)
    if actor.type == ActorType.SERVICE_ACCOUNT:
        return ActorId(ActorType.SERVICE_ACCOUNT, actor.actor_id)
    return None


def _window_overlap(start: datetime, end: datetime) -> Q:
    """
    Annotations whose interval overlaps [start, end].

    A point (null end) matches only when its start is inside the window. A range matches when it
    starts at or before the window end and either ends at or after the window start or is still
    open (null end).
    """
    point = Q(
        interval_type=IntervalType.POINT, start_timestamp__gte=start, start_timestamp__lte=end
    )
    range_ = Q(interval_type=IntervalType.RANGE, start_timestamp__lte=end) & (
        Q(end_timestamp__gte=start) | Q(end_timestamp__isnull=True)
    )
    return point | range_


def _parse_labels(
    labels: Iterable[str], enum_cls: type[AnnotationScope | AnnotationType | Severity], param: str
) -> list[int]:
    by_label = {label: value for value, label in enum_cls.as_choices()}
    try:
        return [by_label[label] for label in labels]
    except KeyError:
        raise ParseError(detail=f"Invalid {param}: must be one of {sorted(by_label)}")
