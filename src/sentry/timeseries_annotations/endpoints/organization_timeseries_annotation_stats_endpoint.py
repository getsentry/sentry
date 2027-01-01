from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from django.db.models import Count, DateTimeField, Exists, Func, Model, OuterRef, Q, QuerySet
from django.db.models.functions import Extract
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.paginator import SequencePaginator
from sentry.api.serializers import serialize
from sentry.api.utils import get_date_range_from_params
from sentry.constants import MAX_ROLLUP_POINTS
from sentry.db.models.manager.base_query_set import BaseQuerySet
from sentry.models.organization import Organization
from sentry.models.release import Release
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.models.releases.release_project import ReleaseProject
from sentry.timeseries_annotations import outages
from sentry.timeseries_annotations.endpoints.organization_timeseries_annotation_endpoint import (
    TimeseriesAnnotationPermission,
)
from sentry.timeseries_annotations.endpoints.serializers import TimeseriesAnnotationSerializer
from sentry.timeseries_annotations.models import (
    AnnotationScope,
    AnnotationType,
    TimeseriesAnnotation,
)
from sentry.utils.dates import get_rollup_from_request

# Releases become a real AnnotationType later; until then they're counted from the Release table.
RELEASES_KEY = "releases"

_SPAN_OP = "timeseries_annotations.stats"

_TYPE_LABELS = dict(AnnotationType.as_choices())
_CATEGORY_LABELS = [label for _, label in AnnotationType.as_choices()] + [RELEASES_KEY]
_SCOPE_BY_LABEL = {label: value for value, label in AnnotationScope.as_choices()}


class TimeseriesAnnotationStatsQuery(TypedDict, total=False):
    scope: set[str]


class TimeseriesAnnotationStatsQuerySerializer(
    serializers.Serializer[None, TimeseriesAnnotationStatsQuery]
):
    scope = serializers.MultipleChoiceField(
        choices=sorted(_SCOPE_BY_LABEL),
        required=False,
        help_text=(
            "Dataset scope. Repeat the parameter to include more than one "
            "(`scope=spans&scope=global`). Each value is exact, so `scope=spans` does not "
            "include `global`. Omit `scope` to include every scope. "
            f"One of: {', '.join(sorted(_SCOPE_BY_LABEL))}."
        ),
    )


@extend_schema(tags=["Timeseries Annotations"])
@cell_silo_endpoint
class OrganizationTimeseriesAnnotationStatsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.DATA_BROWSING
    publish_status = {"GET": ApiPublishStatus.PRIVATE}
    permission_classes = (TimeseriesAnnotationPermission,)

    @extend_schema(parameters=[TimeseriesAnnotationStatsQuerySerializer])
    @traces.trace
    def get(self, request: Request, organization: Organization) -> Response:
        """
        Bucket an organization's timeseries annotations (and releases) into counts per interval.

        Each bucket has a count per type plus `releases`, and pinned annotation rows.
        """
        if not features.has(
            "organizations:timeseries-annotations", organization, actor=request.user
        ):
            raise ResourceDoesNotExist

        start, end = get_date_range_from_params(request.GET)
        rollup = get_rollup_from_request(
            request,
            end - start,
            default_interval=None,
            error=ParseError(detail="Invalid interval. Use a smaller value or a shorter range."),
        )

        categories = _requested_categories(request.GET.getlist("annotationType"))
        type_filter = [value for value, label in AnnotationType.as_choices() if label in categories]
        query = TimeseriesAnnotationStatsQuerySerializer(data=request.GET)
        if not query.is_valid():
            raise ParseError(detail=f"Invalid scope: must be one of {sorted(_SCOPE_BY_LABEL)}")
        # Omit scope to include every scope; a present value is exact.
        raw_scopes = query.validated_data.get("scope") or set()
        scopes = [_SCOPE_BY_LABEL[label] for label in raw_scopes]

        projects = self.get_projects(request, organization)
        project_ids = [p.id for p in projects]
        environments = self.get_environments(request, organization)
        environment_ids = {e.id for e in environments}

        origin = _floor_to_rollup(start, rollup)
        bucket_starts = list(range(_epoch(origin), _epoch(end) + 1, rollup))
        buckets: dict[int, dict[str, int]] = {
            ts: {category: 0 for category in categories} for ts in bucket_starts
        }
        pinned_by_bucket: dict[int, list[Mapping[str, Any]]] = {ts: [] for ts in bucket_starts}

        if type_filter:
            annotations_qs = _annotations_in_window(
                organization,
                project_ids,
                environment_ids,
                type_filter,
                scopes,
                start,
                end,
            )
            self._fill_annotations(buckets, annotations_qs, origin, rollup)
            self._fill_pinned(pinned_by_bucket, annotations_qs, request, rollup)
        if AnnotationType.SENTRY_OUTAGE in type_filter and features.has(
            outages.EXPOSE_FEATURE, organization, actor=request.user
        ):
            self._fill_region_outages(
                buckets, pinned_by_bucket, organization, request, start, end, rollup
            )
        if RELEASES_KEY in categories:
            self._fill_releases(
                buckets, organization, project_ids, environment_ids, start, end, origin, rollup
            )

        rows: list[dict[str, Any]] = [
            {
                "bucketStart": ts,
                "bucketEnd": ts + rollup,
                **buckets[ts],
                "pinned": pinned_by_bucket[ts],
            }
            for ts in bucket_starts
        ]
        return self.paginate(
            request=request,
            paginator=SequencePaginator(list(enumerate(rows)), max_limit=MAX_ROLLUP_POINTS),
            on_results=lambda results: results,
            default_per_page=len(rows) or 1,
            max_per_page=MAX_ROLLUP_POINTS,
        )

    def _fill_annotations(
        self,
        buckets: dict[int, dict[str, int]],
        queryset: BaseQuerySet[TimeseriesAnnotation],
        origin: datetime,
        rollup: int,
    ) -> None:
        with traces.start_span(
            name=f"{_SPAN_OP}.annotations", attributes={"sentry.op": _SPAN_OP}
        ) as span:
            rows = list(
                queryset.annotate(bucket=_bucket_expr("start_timestamp", origin, rollup))
                .values("bucket", "annotation_type")
                .annotate(count=Count("id"))
            )
            if span is not None:
                span.set_attribute("group_row_count", len(rows))
        for row in rows:
            counts = buckets.get(int(row["bucket"]))
            if counts is not None:
                counts[_TYPE_LABELS[row["annotation_type"]]] += row["count"]

    def _fill_pinned(
        self,
        pinned_by_bucket: dict[int, list[Mapping[str, Any]]],
        queryset: BaseQuerySet[TimeseriesAnnotation],
        request: Request,
        rollup: int,
    ) -> None:
        # A second, narrow read: counts stay an aggregate, and this does not join releases.
        # Pinned rows are few; the chart needs the whole annotation to draw the marker.
        with traces.start_span(
            name=f"{_SPAN_OP}.pinned", attributes={"sentry.op": _SPAN_OP}
        ) as span:
            pinned = list(queryset.filter(pinned=True).order_by("start_timestamp", "id"))
            if span is not None:
                span.set_attribute("pinned_count", len(pinned))
        if not pinned:
            return
        serialized = serialize(pinned, request.user, TimeseriesAnnotationSerializer())
        for annotation, payload in zip(pinned, serialized, strict=True):
            bucket = pinned_by_bucket.get(_bucket_start(annotation.start_timestamp, rollup))
            if bucket is not None:
                bucket.append(payload)

    def _fill_region_outages(
        self,
        buckets: dict[int, dict[str, int]],
        pinned_by_bucket: dict[int, list[Mapping[str, Any]]],
        organization: Organization,
        request: Request,
        start: datetime,
        end: datetime,
        rollup: int,
    ) -> None:
        # Region outages are rare, always pinned, and owned by another org, so they get
        # the same separate read as the list endpoint and are served under the reader's org.
        outage_rows = outages.region_outages(start, end)
        if not outage_rows:
            return
        label = _TYPE_LABELS[AnnotationType.SENTRY_OUTAGE]
        serialized = serialize(outage_rows, request.user, TimeseriesAnnotationSerializer())
        for annotation, payload in zip(outage_rows, serialized, strict=True):
            outages.render_for_reader(payload, organization.id)
            bucket_start = _bucket_start(annotation.start_timestamp, rollup)
            counts = buckets.get(bucket_start)
            if counts is not None and label in counts:
                counts[label] += 1
            pinned = pinned_by_bucket.get(bucket_start)
            if pinned is not None:
                pinned.append(payload)

    def _fill_releases(
        self,
        buckets: dict[int, dict[str, int]],
        organization: Organization,
        project_ids: list[int],
        environment_ids: set[int],
        start: datetime,
        end: datetime,
        origin: datetime,
        rollup: int,
    ) -> None:
        # Scope by EXISTS, not a join: a release in several of the selected projects (or
        # environments) would fan out into one row each, so a plain join needs COUNT(DISTINCT) over
        # the whole window. The semijoin keeps one row per release — the date-bounded Release scan
        # drives it, each match is one index probe into the through table.
        if environment_ids:
            membership: QuerySet[Model] = ReleaseProjectEnvironment.objects.filter(
                release_id=OuterRef("id"),
                project_id__in=project_ids,
                environment_id__in=environment_ids,
            )
        else:
            membership = ReleaseProject.objects.filter(
                release_id=OuterRef("id"), project_id__in=project_ids
            )
        with traces.start_span(
            name=f"{_SPAN_OP}.releases", attributes={"sentry.op": _SPAN_OP}
        ) as span:
            rows = list(
                Release.objects.filter(
                    organization_id=organization.id,
                    date_added__gte=start,
                    date_added__lte=end,
                )
                .filter(Exists(membership))
                .annotate(bucket=_bucket_expr("date_added", origin, rollup))
                .values("bucket")
                .annotate(count=Count("id"))
            )
            if span is not None:
                span.set_attribute("release_count", sum(row["count"] for row in rows))
        for row in rows:
            counts = buckets.get(int(row["bucket"]))
            if counts is not None:
                counts[RELEASES_KEY] += row["count"]


def _annotations_in_window(
    organization: Organization,
    project_ids: list[int],
    environment_ids: set[int],
    type_filter: list[int],
    scopes: list[int],
    start: datetime,
    end: datetime,
) -> BaseQuerySet[TimeseriesAnnotation]:
    """Annotations whose start falls in the window, scoped like the list endpoint.

    Project and environment filters still keep org-wide (null) rows. `scope` does not:
    an empty `scopes` means every scope, and a non-empty list is an exact match.
    """
    queryset = (
        TimeseriesAnnotation.objects.within_retention(organization)
        .filter(organization_id=organization.id)
        # Outages are region-wide, read only through the region path (see get_annotations).
        .exclude(annotation_type=AnnotationType.SENTRY_OUTAGE)
        .filter(annotation_type__in=type_filter)
        .filter(start_timestamp__gte=start, start_timestamp__lte=end)
        .filter(Q(project_id__in=project_ids) | Q(project_id__isnull=True))
    )
    if environment_ids:
        queryset = queryset.filter(
            Q(environment_id__in=environment_ids) | Q(environment_id__isnull=True)
        )
    if scopes:
        queryset = queryset.filter(scope__in=scopes)
    return queryset


def _requested_categories(labels: Iterable[str]) -> list[str]:
    """Categories to report. No filter means all annotation types plus releases."""
    requested = list(labels)
    if not requested:
        return list(_CATEGORY_LABELS)
    unknown = [label for label in requested if label not in _CATEGORY_LABELS]
    if unknown:
        raise ParseError(
            detail=f"Invalid annotationType: must be one of {sorted(_CATEGORY_LABELS)}"
        )
    return [category for category in _CATEGORY_LABELS if category in requested]


def _bucket_expr(column: str, origin: datetime, rollup: int) -> Extract:
    """Postgres date_bin rounds `column` down to a rollup boundary; epoch makes it an int key."""
    binned = Func(
        timedelta(seconds=rollup),
        column,
        origin,
        function="date_bin",
        output_field=DateTimeField(),
    )
    return Extract(binned, "epoch")


def _epoch(value: datetime) -> int:
    return int(value.timestamp())


def _floor_to_rollup(value: datetime, rollup: int) -> datetime:
    epoch = _epoch(value)
    return datetime.fromtimestamp(epoch - (epoch % rollup), UTC)


def _bucket_start(value: datetime, rollup: int) -> int:
    """Epoch of the rollup bucket containing `value`.

    The window origin is itself floored onto a rollup boundary, so Postgres
    `date_bin` relative to that origin is the same as flooring to a multiple of
    `rollup`. Counts use `date_bin`; pinned rows use this so both land together.
    """
    epoch = _epoch(value)
    return epoch - (epoch % rollup)
