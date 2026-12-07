from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ConflictError, ResourceDoesNotExist
from sentry.api.paginator import SequencePaginator
from sentry.api.serializers import serialize
from sentry.api.utils import get_date_range_from_params
from sentry.auth.principal import resolve_actor
from sentry.db.models.manager.base_query_set import BaseQuerySet
from sentry.models.organization import Organization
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
from sentry.timeseries_annotations.rarity import annotation_type_counts
from sentry.timeseries_annotations.service import (
    RELEASES_ANNOTATION_TYPE,
    ReleaseAnnotation,
    TimeseriesAnnotationData,
    create_timeseries_annotation,
    get_annotations,
    get_releases,
    get_sdk_config_annotations,
    update_timeseries_annotation,
)
from sentry.viewer_context import ActorId, ActorType


class TimeseriesAnnotationPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:read", "org:write", "org:admin"],
        "POST": ["org:write", "org:admin"],
        "PUT": ["org:write", "org:admin"],
    }


def _external_writes_enabled(request: Request, organization: Organization) -> bool:
    # Customer POST and PUT only. Off unless organizations:timeseries-annotations-external-writes
    # is on, so the list flag can ship without opening writes. Producers use the service, not
    # this route. There is no DELETE handler.
    return features.has(
        "organizations:timeseries-annotations-external-writes",
        organization,
        actor=request.user,
    )


@extend_schema(tags=["Timeseries Annotations"])
@cell_silo_endpoint
class OrganizationTimeseriesAnnotationEndpoint(OrganizationEndpoint):
    owner = ApiOwner.DATA_BROWSING
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
        "POST": ApiPublishStatus.EXPERIMENTAL,
        "PUT": ApiPublishStatus.EXPERIMENTAL,
    }
    permission_classes = (TimeseriesAnnotationPermission,)

    def get(self, request: Request, organization: Organization) -> Response:
        """
        List an organization's timeseries annotations overlapping a time window.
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
        annotation_type_labels = request.GET.getlist("annotationType")
        # The release scan reads sentry_release. With the flag off, this GET is the
        # stored annotation list and does not call get_releases.
        if features.has(
            "organizations:timeseries-annotations-include-releases",
            organization,
            actor=request.user,
        ):
            include_releases, types = _annotation_types(annotation_type_labels)
        else:
            include_releases = False
            parsed_types = _parse_labels(annotation_type_labels, AnnotationType, "annotationType")
            # None means every stored type. An empty list skips the annotation read.
            types = parsed_types or None
        severities = _parse_labels(request.GET.getlist("severity"), Severity, "severity")

        annotations: list[TimeseriesAnnotation] = []
        # None is every stored type. An empty list means the request named no stored type.
        if types != []:
            annotations = get_annotations(
                organization,
                project_ids=project_ids,
                environment_ids=environment_ids,
                start=start,
                end=end,
                scopes=scopes,
                annotation_types=types,
                severities=severities,
            )
            if features.has(
                "organizations:timeseries-annotations-usecase-sdk-config-experimental",
                organization,
                actor=request.user,
            ):
                annotations += get_sdk_config_annotations(
                    organization,
                    projects,
                    start,
                    end,
                    environment_ids=environment_ids,
                    scopes=scopes,
                    annotation_types=types,
                    severities=severities,
                )

        releases = (
            get_releases(organization.id, project_ids, environment_ids, start, end)
            if include_releases
            else []
        )

        # Order stored, derived, and release rows together by start time, id as a stable
        # tiebreaker. The paginator scores by list position so equal-timestamp rows never fall
        # back to comparing model instances (which aren't orderable).
        rows: list[TimeseriesAnnotation | ReleaseAnnotation] = [*annotations, *releases]
        rows.sort(
            key=lambda row: (
                (row.start_timestamp, row.id)
                if isinstance(row, TimeseriesAnnotation)
                else (row.date_added, row.id)
            )
        )

        # Rarity is computed in context of retention period, hardcoded to max 90d.
        counts, window_days = annotation_type_counts(organization)
        return self.paginate(
            request=request,
            paginator=SequencePaginator(list(enumerate(rows))),
            on_results=lambda page: _serialize_page(
                page,
                request.user,
                organization.id,
                rarity_counts=counts,
                rarity_window_days=window_days,
            ),
        )

    def post(self, request: Request, organization: Organization) -> Response:
        """
        Create a timeseries annotation
        """
        if not features.has(
            "organizations:timeseries-annotations", organization, actor=request.user
        ):
            raise ResourceDoesNotExist
        if not _external_writes_enabled(request, organization):
            raise ResourceDoesNotExist

        serializer = TimeseriesAnnotationPostSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data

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

    def put(self, request: Request, organization: Organization) -> Response:
        """
        Update one range annotation selected by id and/or tags.
        """
        if not features.has(
            "organizations:timeseries-annotations", organization, actor=request.user
        ):
            raise ResourceDoesNotExist
        if not _external_writes_enabled(request, organization):
            raise ResourceDoesNotExist

        serializer = TimeseriesAnnotationPutSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data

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


def _parse_labels(
    labels: Iterable[str], enum_cls: type[AnnotationScope | AnnotationType | Severity], param: str
) -> list[int]:
    by_label = {label: value for value, label in enum_cls.as_choices()}
    try:
        return [by_label[label] for label in labels]
    except KeyError:
        raise ParseError(detail=f"Invalid {param}: must be one of {sorted(by_label)}")


def _annotation_types(labels: list[str]) -> tuple[bool, list[int] | None]:
    """Whether the list includes releases, and which stored types to read.

    No ``annotationType`` returns ``None``, meaning every stored type, plus releases.
    ``releases`` is not a stored type. A request that names only that category returns
    an empty list, which skips the annotation read. Scope and severity apply only to
    stored rows.
    """
    if not labels:
        return True, None
    include_releases = RELEASES_ANNOTATION_TYPE in labels
    stored = _parse_labels(
        [label for label in labels if label != RELEASES_ANNOTATION_TYPE],
        AnnotationType,
        "annotationType",
    )
    return include_releases, stored


def _serialize_page(
    page: Sequence[TimeseriesAnnotation | ReleaseAnnotation],
    user: Any,
    organization_id: int,
    *,
    rarity_counts: dict[int, int],
    rarity_window_days: int,
) -> list[dict[str, Any]]:
    stored = [row for row in page if isinstance(row, TimeseriesAnnotation)]
    serialized = serialize(
        stored,
        user,
        TimeseriesAnnotationSerializer(),
        rarity_counts=rarity_counts,
        rarity_window_days=rarity_window_days,
    )
    by_id = {item["id"]: item for item in serialized}
    rendered: list[dict[str, Any]] = []
    for row in page:
        if isinstance(row, TimeseriesAnnotation):
            rendered.append(by_id[str(row.id)])
        else:
            rendered.append(row.as_row(organization_id))
    return rendered
