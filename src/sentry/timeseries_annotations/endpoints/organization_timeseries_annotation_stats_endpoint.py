from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from django.db.models import Count, DateTimeField, Exists, Func, Model, OuterRef, Q, QuerySet
from django.db.models.functions import Extract
from drf_spectacular.utils import extend_schema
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
from sentry.api.utils import get_date_range_from_params
from sentry.constants import MAX_ROLLUP_POINTS
from sentry.models.organization import Organization
from sentry.models.release import Release
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.models.releases.release_project import ReleaseProject
from sentry.timeseries_annotations.endpoints.organization_timeseries_annotation_endpoint import (
    TimeseriesAnnotationPermission,
)
from sentry.timeseries_annotations.models import AnnotationType, TimeseriesAnnotation
from sentry.utils.dates import get_rollup_from_request

# Releases become a real AnnotationType later; until then they're counted from the Release table.
RELEASES_KEY = "releases"

_SPAN_OP = "timeseries_annotations.stats"

_TYPE_LABELS = dict(AnnotationType.as_choices())
_CATEGORY_LABELS = [label for _, label in AnnotationType.as_choices()] + [RELEASES_KEY]


@extend_schema(tags=["Timeseries Annotations"])
@cell_silo_endpoint
class OrganizationTimeseriesAnnotationStatsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.DATA_BROWSING
    publish_status = {"GET": ApiPublishStatus.PRIVATE}
    permission_classes = (TimeseriesAnnotationPermission,)

    @traces.trace
    def get(self, request: Request, organization: Organization) -> Response:
        """
        Bucket an organization's timeseries annotations (and releases) into counts per interval.

        One row per bucket with a count per annotation type plus `releases`. Returns counts, not
        rows, so the response is bounded by the bucket count and never by how many releases exist.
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

        projects = self.get_projects(request, organization)
        project_ids = [p.id for p in projects]
        environments = self.get_environments(request, organization)
        environment_ids = {e.id for e in environments}

        origin = _floor_to_rollup(start, rollup)
        bucket_starts = list(range(_epoch(origin), _epoch(end) + 1, rollup))
        buckets: dict[int, dict[str, int]] = {
            ts: {category: 0 for category in categories} for ts in bucket_starts
        }

        if type_filter:
            self._fill_annotations(
                buckets,
                organization,
                project_ids,
                environment_ids,
                type_filter,
                start,
                end,
                origin,
                rollup,
            )
        if RELEASES_KEY in categories:
            self._fill_releases(
                buckets, organization, project_ids, environment_ids, start, end, origin, rollup
            )

        rows = [
            {"bucketStart": ts, "bucketEnd": ts + rollup, **buckets[ts]} for ts in bucket_starts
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
        organization: Organization,
        project_ids: list[int],
        environment_ids: set[int],
        type_filter: list[int],
        start: datetime,
        end: datetime,
        origin: datetime,
        rollup: int,
    ) -> None:
        queryset = (
            TimeseriesAnnotation.objects.within_retention(organization)
            .filter(organization_id=organization.id)
            .filter(annotation_type__in=type_filter)
            .filter(start_timestamp__gte=start, start_timestamp__lte=end)
            .filter(Q(project_id__in=project_ids) | Q(project_id__isnull=True))
        )
        if environment_ids:
            queryset = queryset.filter(
                Q(environment_id__in=environment_ids) | Q(environment_id__isnull=True)
            )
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
