from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from datetime import UTC, datetime
from functools import cmp_to_key
from typing import Annotated, Any, NotRequired, TypedDict, cast

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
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
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.formats import JsonValue
from sentry.apidocs.parameters import (
    CursorQueryParam,
    GlobalParams,
    OrganizationParams,
    VisibilityParams,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import resolve_actor
from sentry.db.models.manager.base_query_set import BaseQuerySet
from sentry.models.organization import Organization
from sentry.models.project import Project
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
    ANNOTATION_TYPE_RANK,
    RELEASES_ANNOTATION_TYPE,
    ListCursor,
    ListSort,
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
    return features.has(
        "organizations:timeseries-annotations-external-writes",
        organization,
        actor=request.user,
    )


class TimeseriesAnnotationActor(TypedDict):
    type: Annotated[
        str,
        ApiDescription("user when a member created the annotation, or service_account."),
    ]
    id: Annotated[str, ApiDescription("The ID of the user or service account that created it.")]


class TimeseriesAnnotationListItem(TypedDict):
    """Fields shared by stored annotations and release rows."""

    id: Annotated[str, ApiDescription("The annotation ID, or the release ID for a release row.")]
    organizationId: Annotated[str, ApiDescription("The organization ID.")]
    startTimestamp: Annotated[
        datetime,
        ApiDescription("When the annotation starts. For a release, this is the release date."),
    ]
    endTimestamp: Annotated[
        datetime | None,
        ApiDescription("When a range annotation ends. Null for a point annotation or a release."),
    ]
    intervalType: Annotated[
        str,
        ApiDescription("point for one timestamp, or range when endTimestamp is set."),
    ]
    annotationType: Annotated[
        str,
        ApiDescription(
            "custom, feature_flag_change, inbound_filter_change, infrastructure_change, "
            "releases, sdk_config_change_experimental, sdk_update, or sentry_outage."
        ),
    ]
    pinned: Annotated[bool, ApiDescription("Whether the annotation is pinned. Releases are not.")]
    title: Annotated[str, ApiDescription("Short label for the annotation or release.")]
    description: Annotated[str, ApiDescription("Longer text for the annotation or release.")]
    dateAdded: Annotated[
        datetime,
        ApiDescription("When the annotation was created. For a release, this is the release date."),
    ]


class StoredTimeseriesAnnotationListItem(TimeseriesAnnotationListItem):
    projectId: Annotated[
        str | None,
        ApiDescription(
            "The project this annotation belongs to. Null when it applies to the whole organization."
        ),
    ]
    environmentId: Annotated[
        str | None,
        ApiDescription("The environment this annotation belongs to. Null when it is not limited."),
    ]
    scope: Annotated[
        str,
        ApiDescription("global, spans, logs, tracemetrics, errors, or occurrences."),
    ]
    severity: Annotated[str, ApiDescription("low, medium, or high.")]
    tags: Annotated[
        JsonValue | None,
        ApiDescription("Caller-defined tags stored on the annotation. Null when it has none."),
    ]
    createdBy: Annotated[
        TimeseriesAnnotationActor | None,
        ApiDescription("Who created the annotation. Null when no actor was recorded."),
    ]
    createdByLabel: Annotated[
        str | None,
        ApiDescription("Display name stored for the creator. Null when none was stored."),
    ]
    dateUpdated: Annotated[datetime, ApiDescription("When the annotation was last updated.")]
    rarityScore: Annotated[
        float,
        ApiDescription(
            "How rare this annotation type is in the organization's retention window. "
            "Higher means rarer, and the value is in the range (0, 1]."
        ),
    ]
    rarityWindowDays: Annotated[
        int,
        ApiDescription("Days in the window used to compute rarityScore."),
    ]


TimeseriesAnnotationRow = TimeseriesAnnotationListItem | StoredTimeseriesAnnotationListItem


class TimeseriesAnnotationKeysetPage(TypedDict):
    data: Annotated[
        list[TimeseriesAnnotationRow],
        ApiDescription("Annotations and releases on this page, in list order."),
    ]
    annotationCursor: NotRequired[
        Annotated[
            str,
            ApiDescription(
                "Pass this back as annotationCursor, with the same sort and pin, to read the next page of stored annotations. Omitted when that source is finished."
            ),
        ]
    ]
    releaseCursor: NotRequired[
        Annotated[
            str,
            ApiDescription(
                "Pass this back as releaseCursor, with the same sort and pin, to read the next page of releases. Omitted when that source is finished."
            ),
        ]
    ]


TimeseriesAnnotationListBody = list[TimeseriesAnnotationRow] | TimeseriesAnnotationKeysetPage

_SCOPE_PARAM = OpenApiParameter(
    name="scope",
    location="query",
    required=False,
    type=str,
    many=True,
    enum=["global", "spans", "logs", "tracemetrics", "errors", "occurrences"],
    description="Limit stored annotations to these scopes. Repeat the parameter for more than one. Does not filter releases.",
)
_ANNOTATION_TYPE_PARAM = OpenApiParameter(
    name="annotationType",
    location="query",
    required=False,
    type=str,
    many=True,
    enum=[
        "custom",
        "feature_flag_change",
        "inbound_filter_change",
        "infrastructure_change",
        "releases",
        "sdk_config_change_experimental",
        "sdk_update",
        "sentry_outage",
    ],
    description="Limit the list to these types. Include releases to add release markers. Repeat the parameter for more than one. Omit it to return every stored type and releases.",
)
_SEVERITY_PARAM = OpenApiParameter(
    name="severity",
    location="query",
    required=False,
    type=str,
    many=True,
    enum=["low", "medium", "high"],
    description="Limit stored annotations to these severities. Repeat the parameter for more than one. Does not filter releases.",
)
_SORT_PARAM = OpenApiParameter(
    name="sort",
    location="query",
    required=False,
    type=str,
    enum=["timestamp", "-timestamp", "annotationType", "-annotationType"],
    description="Order the list by this attribute. A leading - is descending. The default is timestamp, oldest first. Send the same value with the cursors.",
)
_PIN_PARAM = OpenApiParameter(
    name="pin",
    location="query",
    required=False,
    type=str,
    enum=["pinned"],
    description="Send pin=pinned to list pinned annotations before the others. Without it, pinned does not change order. Send the same value with the cursors.",
)
_PAGE_SIZE_PARAM = OpenApiParameter(
    name="pageSize",
    location="query",
    required=False,
    type=int,
    description="Rows in one keyset page. The default and the maximum are 100. Sending pageSize, annotationCursor, or releaseCursor selects keyset pagination instead of cursor and per_page.",
)
_ANNOTATION_CURSOR_PARAM = OpenApiParameter(
    name="annotationCursor",
    location="query",
    required=False,
    type=str,
    description="Cursor for stored annotations from the previous keyset page. Omit it on the first page. Omit it on a later page when the previous response had no annotationCursor.",
)
_RELEASE_CURSOR_PARAM = OpenApiParameter(
    name="releaseCursor",
    location="query",
    required=False,
    type=str,
    description="Cursor for releases from the previous keyset page. Omit it on the first page. Omit it on a later page when the previous response had no releaseCursor.",
)


@extend_schema(tags=["Timeseries Annotations"])
@cell_silo_endpoint
class OrganizationTimeseriesAnnotationEndpoint(OrganizationEndpoint):
    owner = ApiOwner.DATA_BROWSING
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.EXPERIMENTAL,
        "PUT": ApiPublishStatus.EXPERIMENTAL,
    }
    permission_classes = (TimeseriesAnnotationPermission,)

    @extend_schema(
        operation_id="listOrganizationTimeseriesAnnotations",
        summary="List an Organization's Timeseries Annotations",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            GlobalParams.ENVIRONMENT,
            OrganizationParams.PROJECT,
            _SCOPE_PARAM,
            _ANNOTATION_TYPE_PARAM,
            _SEVERITY_PARAM,
            _SORT_PARAM,
            _PIN_PARAM,
            _PAGE_SIZE_PARAM,
            _ANNOTATION_CURSOR_PARAM,
            _RELEASE_CURSOR_PARAM,
            CursorQueryParam,
            VisibilityParams.PER_PAGE,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationTimeseriesAnnotationListResponse",
                TimeseriesAnnotationListBody,
            ),
        },
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[TimeseriesAnnotationListBody]:
        """
        List an organization's timeseries annotations overlapping a time window.

        ``pageSize``, ``annotationCursor``, or ``releaseCursor`` reads one limited
        slice from each source and merges that page. A request with none of those
        params keeps the single ``cursor``.

        ``sort`` is ``timestamp`` or ``annotationType``, with a leading ``-`` for
        descending. The default is ``timestamp``. ``pin=pinned`` leads with pinned
        rows, the same idea as dashboards' ``pin=favorites``. Without ``pin``, the
        pinned flag does not change order. Pinned rows still use the same filters
        and the same page.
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
        include_releases, types = _annotation_types(annotation_type_labels)
        severities = _parse_labels(request.GET.getlist("severity"), Severity, "severity")
        sort = _parse_sort(request)

        if _uses_keyset(request):
            return cast(
                "Response[TimeseriesAnnotationListBody]",
                _keyset_page(
                    request,
                    organization,
                    projects=projects,
                    project_ids=project_ids,
                    environment_ids=environment_ids,
                    start=start,
                    end=end,
                    scopes=scopes,
                    types=types,
                    severities=severities,
                    include_releases=include_releases,
                    sort=sort,
                ),
            )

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

        # The paginator scores by list position so equal keys never fall back to
        # comparing model instances (which aren't orderable). Annotations are listed
        # first, and the sort is stable, so a full tie keeps the annotation.
        rows: list[TimeseriesAnnotation | ReleaseAnnotation] = [*annotations, *releases]
        rows.sort(key=cmp_to_key(lambda left, right: _cmp_rows(left, right, sort)))

        # Rarity is computed in context of retention period, hardcoded to max 90d.
        counts, window_days = annotation_type_counts(organization)
        return cast(
            "Response[TimeseriesAnnotationListBody]",
            self.paginate(
                request=request,
                paginator=SequencePaginator(list(enumerate(rows))),
                on_results=lambda page: _serialize_page(
                    page,
                    request.user,
                    organization.id,
                    rarity_counts=counts,
                    rarity_window_days=window_days,
                ),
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


_DEFAULT_PAGE_SIZE = 100
_MAX_PAGE_SIZE = 100
_KEYSET_PARAMS = ("pageSize", "annotationCursor", "releaseCursor")
_TYPE_LABELS = dict(AnnotationType.as_choices())
_SORT_FIELDS = ("timestamp", "annotationType")
_PIN_VALUE = "pinned"


def _uses_keyset(request: Request) -> bool:
    return any(name in request.GET for name in _KEYSET_PARAMS)


def _keyset_page(
    request: Request,
    organization: Organization,
    *,
    projects: Sequence[Project],
    project_ids: Sequence[int],
    environment_ids: Collection[int],
    start: datetime,
    end: datetime,
    scopes: Sequence[int],
    types: list[int] | None,
    severities: Sequence[int],
    include_releases: bool,
    sort: ListSort,
) -> Response[TimeseriesAnnotationKeysetPage]:
    """One merged page. Each source is limited, then the two slices share one order."""
    page_size = _page_size(request)
    # A continuation sends at least one cursor. A missing cursor on that request means
    # that source is finished. The first request sends neither, so both sources start
    # at the window.
    continuation = "annotationCursor" in request.GET or "releaseCursor" in request.GET
    annotation_after = (
        _parse_cursor(request.GET.get("annotationCursor"), "annotationCursor", sort, releases=False)
        if "annotationCursor" in request.GET
        else None
    )
    release_after = (
        _parse_cursor(request.GET.get("releaseCursor"), "releaseCursor", sort, releases=True)
        if "releaseCursor" in request.GET
        else None
    )
    read_annotations = types != [] and (not continuation or annotation_after is not None)
    read_releases = include_releases and (not continuation or release_after is not None)

    annotations = (
        _annotation_slice(
            request,
            organization,
            projects=projects,
            project_ids=project_ids,
            environment_ids=environment_ids,
            start=start,
            end=end,
            scopes=scopes,
            types=types,
            severities=severities,
            after=annotation_after,
            limit=page_size,
            sort=sort,
        )
        if read_annotations
        else []
    )
    releases = (
        get_releases(
            organization.id,
            project_ids,
            environment_ids,
            start,
            end,
            after=release_after,
            limit=page_size,
            sort=sort,
        )
        if read_releases
        else []
    )
    page, annotations_consumed, releases_consumed = _merge_slices(
        annotations, releases, page_size, sort
    )
    counts, window_days = annotation_type_counts(organization)
    body: dict[str, Any] = {
        "data": _serialize_page(
            page,
            request.user,
            organization.id,
            rarity_counts=counts,
            rarity_window_days=window_days,
        )
    }
    if read_annotations:
        annotation_cursor = _advance_cursor(
            annotations, annotations_consumed, page_size, annotation_after, sort
        )
        if annotation_cursor is not None:
            body["annotationCursor"] = _format_cursor(annotation_cursor, sort)
    if read_releases:
        release_cursor = _advance_cursor(
            releases, releases_consumed, page_size, release_after, sort
        )
        if release_cursor is not None:
            body["releaseCursor"] = _format_cursor(release_cursor, sort)
    return cast("Response[TimeseriesAnnotationKeysetPage]", Response(body))


def _annotation_slice(
    request: Request,
    organization: Organization,
    *,
    projects: Sequence[Project],
    project_ids: Sequence[int],
    environment_ids: Collection[int],
    start: datetime,
    end: datetime,
    scopes: Sequence[int],
    types: list[int] | None,
    severities: Sequence[int],
    after: ListCursor | None,
    limit: int,
    sort: ListSort,
) -> list[TimeseriesAnnotation]:
    stored = get_annotations(
        organization,
        project_ids=project_ids,
        environment_ids=environment_ids,
        start=start,
        end=end,
        scopes=scopes,
        annotation_types=types,
        severities=severities,
        after=after,
        limit=limit,
        sort=sort,
    )
    if not features.has(
        "organizations:timeseries-annotations-usecase-sdk-config-experimental",
        organization,
        actor=request.user,
    ):
        return stored
    derived = [
        row
        for row in get_sdk_config_annotations(
            organization,
            projects,
            start,
            end,
            environment_ids=environment_ids,
            scopes=scopes,
            annotation_types=types,
            severities=severities,
        )
        if _is_after(row, after, sort)
    ]
    if not derived:
        return stored
    stored.extend(derived)
    stored.sort(key=cmp_to_key(lambda left, right: _cmp_rows(left, right, sort)))
    return stored[:limit]


def _merge_slices(
    annotations: Sequence[TimeseriesAnnotation],
    releases: Sequence[ReleaseAnnotation],
    page_size: int,
    sort: ListSort,
) -> tuple[list[TimeseriesAnnotation | ReleaseAnnotation], int, int]:
    """Take ``page_size`` rows in list order.

    Equal keys keep the annotation first. The cursor is the last row of that source
    that landed on the page, not the last row the query fetched.
    """
    page: list[TimeseriesAnnotation | ReleaseAnnotation] = []
    annotation_index = 0
    release_index = 0
    while len(page) < page_size and (
        annotation_index < len(annotations) or release_index < len(releases)
    ):
        annotation_is_next = release_index >= len(releases) or (
            annotation_index < len(annotations)
            and _cmp_rows(annotations[annotation_index], releases[release_index], sort) <= 0
        )
        if annotation_is_next:
            page.append(annotations[annotation_index])
            annotation_index += 1
        else:
            page.append(releases[release_index])
            release_index += 1
    return page, annotation_index, release_index


def _advance_cursor(
    rows: Sequence[TimeseriesAnnotation | ReleaseAnnotation],
    consumed: int,
    page_size: int,
    incoming: ListCursor | None,
    sort: ListSort,
) -> ListCursor | None:
    """Cursor for the next read, or None when this source is finished.

    A short slice that was fully consumed is finished. A slice that contributed no
    row keeps the incoming cursor. The first page has no incoming cursor, so that
    idle source resumes just before its first unread row.
    """
    if not rows or (consumed == len(rows) and len(rows) < page_size):
        return None
    if consumed == 0:
        if incoming is not None:
            return incoming
        return _predecessor(_row_cursor(rows[0]), sort)
    return _row_cursor(rows[consumed - 1])


def _predecessor(cursor: ListCursor, sort: ListSort) -> ListCursor:
    # The next filter is exclusive. Step the id so this row is still included.
    row_id = cursor.row_id + 1 if sort.descending else cursor.row_id - 1
    return ListCursor(
        pinned=cursor.pinned,
        timestamp=cursor.timestamp,
        row_id=row_id,
        annotation_type=cursor.annotation_type,
    )


def _row_cursor(row: TimeseriesAnnotation | ReleaseAnnotation) -> ListCursor:
    if isinstance(row, TimeseriesAnnotation):
        return ListCursor(
            pinned=bool(row.pinned),
            timestamp=row.start_timestamp,
            row_id=row.id,
            annotation_type=_TYPE_LABELS[row.annotation_type],
        )
    return ListCursor(
        pinned=False,
        timestamp=row.date_added,
        row_id=row.id,
        annotation_type=RELEASES_ANNOTATION_TYPE,
    )


def _cmp_rows(
    left: TimeseriesAnnotation | ReleaseAnnotation,
    right: TimeseriesAnnotation | ReleaseAnnotation,
    sort: ListSort,
) -> int:
    return _cmp_cursors(_row_cursor(left), _row_cursor(right), sort)


def _cmp_cursors(left: ListCursor, right: ListCursor, sort: ListSort) -> int:
    """Direction flips type, time, and id. ``pin`` leads with pinned rows and stays put."""
    if sort.pin and left.pinned != right.pinned:
        return -1 if left.pinned else 1
    if sort.field == "annotationType":
        type_order = (
            ANNOTATION_TYPE_RANK[left.annotation_type or ""]
            - ANNOTATION_TYPE_RANK[right.annotation_type or ""]
        )
        if sort.descending:
            type_order = -type_order
        if type_order != 0:
            return -1 if type_order < 0 else 1
    if left.timestamp != right.timestamp:
        earlier = left.timestamp < right.timestamp
        return -1 if earlier != sort.descending else 1
    if left.row_id != right.row_id:
        smaller = left.row_id < right.row_id
        return -1 if smaller != sort.descending else 1
    return 0


def _is_after(row: TimeseriesAnnotation, cursor: ListCursor | None, sort: ListSort) -> bool:
    if cursor is None:
        return True
    return _cmp_cursors(cursor, _row_cursor(row), sort) < 0


def _page_size(request: Request) -> int:
    raw = request.GET.get("pageSize")
    if raw is None:
        return _DEFAULT_PAGE_SIZE
    try:
        size = int(raw)
    except ValueError:
        raise ParseError(detail="Invalid pageSize: must be a positive integer")
    if size < 1:
        raise ParseError(detail="Invalid pageSize: must be a positive integer")
    return min(size, _MAX_PAGE_SIZE)


def _parse_sort(request: Request) -> ListSort:
    raw = request.GET.get("sort")
    pin = _parse_pin(request)
    if not raw:
        return ListSort("timestamp", False, pin)
    descending = raw.startswith("-")
    field = raw[1:] if descending else raw
    if field not in _SORT_FIELDS:
        raise ParseError(detail="Invalid sort: must be timestamp or annotationType")
    return ListSort(field, descending, pin)


def _parse_pin(request: Request) -> bool:
    if "pin" not in request.GET:
        return False
    if request.GET.get("pin") == _PIN_VALUE:
        return True
    raise ParseError(detail="Invalid pin: must be pinned")


def _parse_cursor(raw: str | None, param: str, sort: ListSort, *, releases: bool) -> ListCursor:
    if not raw:
        raise ParseError(detail=f"Invalid {param}")
    try:
        pinned, annotation_type, timestamp_text, id_text = _cursor_parts(raw.split(","), sort)
        row_id = int(id_text)
        moment = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
    except (KeyError, ValueError):
        raise ParseError(detail=f"Invalid {param}")
    if annotation_type is not None and annotation_type not in ANNOTATION_TYPE_RANK:
        raise ParseError(detail=f"Invalid {param}")
    if releases and (pinned or annotation_type not in (None, RELEASES_ANNOTATION_TYPE)):
        raise ParseError(detail=f"Invalid {param}")
    if not releases and annotation_type == RELEASES_ANNOTATION_TYPE:
        raise ParseError(detail=f"Invalid {param}")
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, UTC)
    return ListCursor(
        pinned=pinned,
        timestamp=moment,
        row_id=row_id,
        annotation_type=annotation_type,
    )


def _cursor_parts(parts: list[str], sort: ListSort) -> tuple[bool, str | None, str, str]:
    """Cursor fields follow the order: pin, then annotationType, then time and id."""
    expected = 2 + int(sort.pin) + int(sort.field == "annotationType")
    if len(parts) != expected:
        raise ValueError
    index = 0
    pinned = False
    annotation_type = None
    if sort.pin:
        pinned = _pinned_bit(parts[index])
        index += 1
    if sort.field == "annotationType":
        annotation_type = parts[index]
        index += 1
    return pinned, annotation_type, parts[index], parts[index + 1]


def _pinned_bit(raw: str) -> bool:
    if raw == "1":
        return True
    if raw == "0":
        return False
    raise ValueError


def _format_cursor(cursor: ListCursor, sort: ListSort) -> str:
    moment = cursor.timestamp
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, UTC)
    else:
        moment = moment.astimezone(UTC)
    stamp = moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    parts: list[str] = []
    if sort.pin:
        parts.append("1" if cursor.pinned else "0")
    if sort.field == "annotationType":
        parts.append(cursor.annotation_type or "")
    parts.append(stamp)
    parts.append(str(cursor.row_id))
    return ",".join(parts)
