from __future__ import annotations

import dataclasses
import logging
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any

import orjson
from django.db.models import Case, Exists, IntegerField, OuterRef, Q, QuerySet, Value, When
from django.utils import timezone
from sentry_relay.exceptions import RelayError
from sentry_relay.processing import parse_release
from sentry_sdk import traces

from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.models.releases.release_project import ReleaseProject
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
from sentry.utils import metrics
from sentry.utils.query import RangeQuerySetWrapper
from sentry.viewer_context import ActorId, ActorType

logger = logging.getLogger(__name__)

_BULK_BATCH_SIZE = 1000


@dataclasses.dataclass(frozen=True)
class TimeseriesAnnotationData:
    """
    A timeseries annotation as data
    """

    organization_id: int
    annotation_type: AnnotationType
    description: str
    start_timestamp: datetime
    title: str = ""

    project_id: int | None = None
    environment_id: int | None = None
    end_timestamp: datetime | None = None
    interval_type: IntervalType = IntervalType.POINT
    scope: AnnotationScope = AnnotationScope.GLOBAL
    severity: Severity = Severity.LOW
    pinned: bool = False
    tags: Mapping[str, Any] | None = None

    created_by: ActorId | None = None
    created_by_label: str | None = None

    id: int | None = None
    date_added: datetime | None = None
    date_updated: datetime | None = None

    @classmethod
    def from_model(cls, annotation: TimeseriesAnnotation) -> TimeseriesAnnotationData:
        return cls(
            id=annotation.id,
            organization_id=annotation.organization_id,
            project_id=annotation.project_id,
            environment_id=annotation.environment_id,
            annotation_type=AnnotationType(annotation.annotation_type),
            title=annotation.title,
            description=annotation.description,
            start_timestamp=annotation.start_timestamp,
            end_timestamp=annotation.end_timestamp,
            interval_type=IntervalType(annotation.interval_type),
            scope=AnnotationScope(annotation.scope),
            severity=Severity(annotation.severity),
            pinned=annotation.pinned,
            tags=annotation.tags,
            created_by=_actor_from_model(annotation),
            created_by_label=annotation.created_by_label,
            date_added=annotation.date_added,
            date_updated=annotation.date_updated,
        )


def _actor_from_model(annotation: TimeseriesAnnotation) -> ActorId | None:
    if annotation.created_by_id is not None:
        return ActorId(ActorType.USER, annotation.created_by_id)
    if annotation.created_by_service_account_id is not None:
        return ActorId(ActorType.SERVICE_ACCOUNT, annotation.created_by_service_account_id)
    return None


def _actor_columns(actor: ActorId | None) -> tuple[int | None, int | None]:
    """Map an ``ActorId`` to the ``(created_by_id, created_by_service_account_id)`` columns."""
    if actor is None:
        return None, None
    if actor.type == ActorType.USER:
        return actor.id, None
    if actor.type == ActorType.SERVICE_ACCOUNT:
        return None, actor.id
    return None, None


def create_timeseries_annotation(data: TimeseriesAnnotationData) -> TimeseriesAnnotation:
    """Create a timeseries annotation."""
    created_by_id, created_by_service_account_id = _actor_columns(data.created_by)

    annotation = TimeseriesAnnotation.objects.create(
        organization_id=data.organization_id,
        project_id=data.project_id,
        environment_id=data.environment_id,
        start_timestamp=data.start_timestamp,
        end_timestamp=data.end_timestamp,
        interval_type=data.interval_type,
        annotation_type=data.annotation_type,
        scope=data.scope,
        severity=data.severity,
        pinned=data.pinned,
        title=data.title,
        description=data.description,
        tags=dict(data.tags) if data.tags is not None else None,
        created_by_id=created_by_id,
        created_by_service_account_id=created_by_service_account_id,
        created_by_label=data.created_by_label,
        updated_by_id=created_by_id,
        updated_by_service_account_id=created_by_service_account_id,
        updated_by_label=data.created_by_label,
    )
    metrics.incr(
        "timeseries_annotations.created",
        tags={
            "annotation_type": AnnotationType(annotation.annotation_type).name.lower(),
            "interval_type": IntervalType(annotation.interval_type).name.lower(),
            "severity": Severity(annotation.severity).name.lower(),
        },
    )
    return annotation


def bulk_create_region_outage_annotations(data: TimeseriesAnnotationData) -> int:
    """
    Write one outage annotation into every active organization in this region.

    ``data.organization_id`` is ignored: the row is fanned out to all active orgs, differing
    only by ``organization_id``. A region's database holds only its own orgs, so iterating
    active orgs here is region-scoped. Returns the number of rows created.
    """
    created_by_id, created_by_service_account_id = _actor_columns(data.created_by)
    tags = dict(data.tags) if data.tags is not None else None

    def _row(organization_id: int) -> TimeseriesAnnotation:
        return TimeseriesAnnotation(
            organization_id=organization_id,
            project_id=data.project_id,
            environment_id=data.environment_id,
            start_timestamp=data.start_timestamp,
            end_timestamp=data.end_timestamp,
            interval_type=data.interval_type,
            annotation_type=data.annotation_type,
            scope=data.scope,
            severity=data.severity,
            pinned=data.pinned,
            title=data.title,
            description=data.description,
            tags=tags,
            created_by_id=created_by_id,
            created_by_service_account_id=created_by_service_account_id,
            created_by_label=data.created_by_label,
            updated_by_id=created_by_id,
            updated_by_service_account_id=created_by_service_account_id,
            updated_by_label=data.created_by_label,
        )

    interval_tag = IntervalType(data.interval_type).name.lower()

    def _flush(batch: list[TimeseriesAnnotation]) -> int:
        """Insert one batch. bulk_create is a single autocommitting INSERT, so a failure rolls
        back only this batch and the rest of the region still gets the outage; no wrapping
        transaction is needed, and the lock lasts one short append."""
        if not batch:
            return 0
        try:
            TimeseriesAnnotation.objects.bulk_create(batch)
        except Exception:
            logger.exception("timeseries_annotations.region_outage_batch_failed")
            metrics.incr(
                "timeseries_annotations.region_outage_batch_failed",
                tags={"interval_type": interval_tag},
            )
            return 0
        return len(batch)

    created = 0
    failed = 0
    with traces.start_span(name="timeseries_annotations.bulk_create_region_outage") as span:
        active_org_ids = RangeQuerySetWrapper(
            Organization.objects.filter(status=OrganizationStatus.ACTIVE).values_list(
                "id", flat=True
            ),
            step=_BULK_BATCH_SIZE,
            result_value_getter=lambda org_id: org_id,
        )
        batch: list[TimeseriesAnnotation] = []
        for org_id in active_org_ids:
            batch.append(_row(org_id))
            if len(batch) >= _BULK_BATCH_SIZE:
                written = _flush(batch)
                created += written
                failed += len(batch) - written
                batch = []
        written = _flush(batch)
        created += written
        failed += len(batch) - written
        if span is not None:
            span.set_attribute("rows_created", created)
            span.set_attribute("rows_failed", failed)

    metrics.incr(
        "timeseries_annotations.region_outage_created",
        amount=created,
        tags={"interval_type": interval_tag},
    )
    return created


def bulk_close_region_outage_annotations(
    incident_tags: Mapping[str, Any],
    end_timestamp: datetime,
    updated_by_label: str,
) -> int:
    """
    Close every open outage row in this region for one incident, selected by its tags.

    Matches open (null-end) outage ranges whose tags contain ``incident_tags`` across all orgs
    in the region and sets their end timestamp in one UPDATE. Already-closed rows are excluded,
    so a retried close updates nothing. Returns the number of rows closed.
    """
    with traces.start_span(name="timeseries_annotations.bulk_close_region_outage") as span:
        closed = TimeseriesAnnotation.objects.filter(
            annotation_type=AnnotationType.SENTRY_OUTAGE,
            interval_type=IntervalType.RANGE,
            end_timestamp__isnull=True,
            tags__contains=dict(incident_tags),
        ).update(
            end_timestamp=end_timestamp,
            # auto_now does not fire on a queryset .update(), so set date_updated explicitly.
            date_updated=timezone.now(),
            updated_by_id=None,
            updated_by_service_account_id=None,
            updated_by_label=updated_by_label,
        )
        if span is not None:
            span.set_attribute("rows_closed", closed)

    metrics.incr("timeseries_annotations.region_outage_closed", amount=closed)
    return closed


def update_timeseries_annotation(
    annotation: TimeseriesAnnotation,
    *,
    updated_by: ActorId | None,
    title: str | None = None,
    description: str | None = None,
    severity: Severity | None = None,
    end_timestamp: datetime | None = None,
    set_end_timestamp: bool = False,
) -> TimeseriesAnnotation:
    """Update one annotation. ``set_end_timestamp`` distinguishes an omitted end from null."""
    if (
        set_end_timestamp
        and end_timestamp is not None
        and end_timestamp < annotation.start_timestamp
    ):
        raise ValueError("endTimestamp must be at or after startTimestamp")

    if title is not None:
        annotation.title = title
    if description is not None:
        annotation.description = description
    if severity is not None:
        annotation.severity = severity
    if set_end_timestamp:
        annotation.end_timestamp = end_timestamp

    # The updater check allows only one of user, service account, or label.
    updated_by_id, updated_by_service_account_id = _actor_columns(updated_by)
    annotation.updated_by_id = updated_by_id
    annotation.updated_by_service_account_id = updated_by_service_account_id
    annotation.updated_by_label = None
    annotation.save(
        update_fields=[
            "title",
            "description",
            "severity",
            "end_timestamp",
            "updated_by_id",
            "updated_by_service_account_id",
            "updated_by_label",
            "date_updated",
        ]
    )
    metrics.incr(
        "timeseries_annotations.updated",
        tags={
            "annotation_type": AnnotationType(annotation.annotation_type).name.lower(),
            "interval_type": IntervalType(annotation.interval_type).name.lower(),
            "severity": Severity(annotation.severity).name.lower(),
        },
    )
    return annotation


@dataclasses.dataclass(frozen=True, slots=True)
class ListSort:
    """List order. ``field`` is ``timestamp`` or ``annotationType``.

    ``descending`` flips that field, the start time, and the id. ``pin`` leads
    with pinned rows and is not flipped by direction.
    """

    field: str
    descending: bool
    pin: bool = False


@dataclasses.dataclass(frozen=True, slots=True)
class ListCursor:
    """Exclusive position in :class:`ListSort` order.

    ``annotation_type`` is the type label. It is set when the sort field is
    ``annotationType``. ``pinned`` is set when the request opted into ``pin``.
    """

    pinned: bool
    timestamp: datetime
    row_id: int
    annotation_type: str | None = None


# Alphabetical type labels, including the release category. The annotation query
# and the in-memory merge both use this rank so a limited slice is a prefix of
# the merged order.
_ANNOTATION_TYPE_LABELS = (
    "custom",
    "feature_flag_change",
    "inbound_filter_change",
    "infrastructure_change",
    "releases",
    "sdk_config_change_experimental",
    "sdk_update",
    "sentry_outage",
)
ANNOTATION_TYPE_RANK = {label: index for index, label in enumerate(_ANNOTATION_TYPE_LABELS)}
_DEFAULT_SORT = ListSort("timestamp", False)


def get_annotations(
    organization: Organization,
    *,
    project_ids: Collection[int],
    environment_ids: Collection[int],
    start: datetime,
    end: datetime,
    scopes: Collection[int],
    annotation_types: Collection[int] | None,
    severities: Collection[int],
    after: ListCursor | None = None,
    limit: int | None = None,
    sort: ListSort = _DEFAULT_SORT,
) -> list[TimeseriesAnnotation]:
    """Stored annotations overlapping ``[start, end]``.

    ``annotation_types`` of None means every stored type. A project or environment
    filter still includes org-wide rows (null project or environment). Pinned rows
    use those same filters.

    ``after`` is an exclusive keyset in ``sort`` order. ``limit`` reads that many
    rows in that order and stops there. Pinned rows lead only when ``sort.pin``.
    """
    queryset = (
        TimeseriesAnnotation.objects.within_retention(organization)
        .filter(organization_id=organization.id)
        .filter(_window_overlap(start, end))
        .filter(Q(project_id__in=project_ids) | Q(project_id__isnull=True))
    )
    if environment_ids:
        queryset = queryset.filter(
            Q(environment_id__in=environment_ids) | Q(environment_id__isnull=True)
        )
    if scopes:
        queryset = queryset.filter(scope__in=scopes)
    if annotation_types:
        queryset = queryset.filter(annotation_type__in=annotation_types)
    if severities:
        queryset = queryset.filter(severity__in=severities)
    if sort.field == "annotationType" and (after is not None or limit is not None):
        queryset = queryset.annotate(_annotation_type_rank=_annotation_type_rank_expression())
    if after is not None:
        queryset = queryset.filter(_annotation_after(after, sort))
    if limit is not None:
        queryset = queryset.order_by(*_annotation_order(sort))[:limit]

    with traces.start_span(
        name="timeseries_annotations.list.annotations",
        attributes={"sentry.op": "timeseries_annotations.list"},
    ) as span:
        annotations = list(queryset)
        if span is not None:
            span.set_attribute("annotation_count", len(annotations))
    return annotations


def _annotation_type_rank_expression() -> Case:
    return Case(
        *[
            When(annotation_type=value, then=Value(ANNOTATION_TYPE_RANK[label]))
            for value, label in AnnotationType.as_choices()
        ],
        default=Value(len(ANNOTATION_TYPE_RANK)),
        output_field=IntegerField(),
    )


def _annotation_order(sort: ListSort) -> list[str]:
    direction = "-" if sort.descending else ""
    order: list[str] = ["-pinned"] if sort.pin else []
    if sort.field == "annotationType":
        order.append(f"{direction}_annotation_type_rank")
    order.extend([f"{direction}start_timestamp", f"{direction}id"])
    return order


def _annotation_after(cursor: ListCursor, sort: ListSort) -> Q:
    """Rows strictly after ``cursor`` in ``sort`` order."""
    time_lookup = "start_timestamp__lt" if sort.descending else "start_timestamp__gt"
    id_lookup = "id__lt" if sort.descending else "id__gt"
    later_in_group = Q(**{time_lookup: cursor.timestamp}) | (
        Q(start_timestamp=cursor.timestamp) & Q(**{id_lookup: cursor.row_id})
    )
    if sort.field == "annotationType":
        rank = ANNOTATION_TYPE_RANK[cursor.annotation_type or ""]
        rank_lookup = (
            "_annotation_type_rank__lt" if sort.descending else "_annotation_type_rank__gt"
        )
        later_in_group = Q(**{rank_lookup: rank}) | (Q(_annotation_type_rank=rank) & later_in_group)
    if not sort.pin:
        return later_in_group
    if cursor.pinned:
        return (Q(pinned=True) & later_in_group) | Q(pinned=False)
    return Q(pinned=False) & later_in_group


def get_sdk_config_annotations(
    organization: Organization,
    projects: Sequence[Project],
    start: datetime,
    end: datetime,
    *,
    environment_ids: Collection[int],
    scopes: Collection[int],
    annotation_types: Collection[int] | None,
    severities: Collection[int],
) -> list[TimeseriesAnnotation]:
    """SDK-config-change rows derived from the metric. Never persisted.

    A metrics-read failure returns no rows so the list still succeeds. The same
    scope, type, severity, and environment rules as :func:`get_annotations` apply,
    including org-wide rows when an environment filter is set.
    """
    try:
        derived = sdk_config_change_as_annotations(organization, projects, start, end)
    except Exception:
        logger.exception("timeseries_annotations.sdk_config_producer_failed")
        return []
    return [
        annotation
        for annotation in derived
        if _matches_list_filters(
            annotation,
            environment_ids=environment_ids,
            scopes=scopes,
            annotation_types=annotation_types,
            severities=severities,
        )
    ]


def _matches_list_filters(
    annotation: TimeseriesAnnotation,
    *,
    environment_ids: Collection[int],
    scopes: Collection[int],
    annotation_types: Collection[int] | None,
    severities: Collection[int],
) -> bool:
    if (
        environment_ids
        and annotation.environment_id not in environment_ids
        and annotation.environment_id is not None
    ):
        return False
    if scopes and annotation.scope not in scopes:
        return False
    if annotation_types and annotation.annotation_type not in annotation_types:
        return False
    if severities and annotation.severity not in severities:
        return False
    return True


def _window_overlap(start: datetime, end: datetime) -> Q:
    """Annotations whose interval overlaps ``[start, end]``.

    A point (null end) matches only when its start is inside the window. A range
    matches when it starts at or before the window end and either ends at or after
    the window start or is still open (null end).
    """
    point = Q(
        interval_type=IntervalType.POINT, start_timestamp__gte=start, start_timestamp__lte=end
    )
    range_ = Q(interval_type=IntervalType.RANGE, start_timestamp__lte=end) & (
        Q(end_timestamp__gte=start) | Q(end_timestamp__isnull=True)
    )
    return point | range_


# List category for releases read from sentry_release. Not an AnnotationType.
RELEASES_ANNOTATION_TYPE = "releases"


@dataclasses.dataclass(frozen=True, slots=True)
class ReleaseAnnotation:
    """A release row shaped for the annotation list. Not a TimeseriesAnnotation."""

    id: int
    date_added: datetime
    title: str
    description: str

    def as_row(self, organization_id: int) -> dict[str, Any]:
        # id is sentry_release.id, the Release primary key.
        return {
            "id": str(self.id),
            "organizationId": str(organization_id),
            "startTimestamp": self.date_added,
            "endTimestamp": None,
            "intervalType": "point",
            "annotationType": RELEASES_ANNOTATION_TYPE,
            "pinned": False,
            "title": self.title,
            "description": self.description,
            "dateAdded": self.date_added,
        }


@dataclasses.dataclass(frozen=True, slots=True)
class _ReleaseRow:
    """Columns read from one ``sentry_release`` row. Not a list response."""

    id: int
    version: str
    date_added: datetime
    date_released: datetime | None
    commit_count: int | None
    authors: Sequence[str] | None
    last_deploy_id: int | None


def get_releases(
    organization_id: int,
    project_ids: Collection[int],
    environment_ids: Collection[int],
    start: datetime,
    end: datetime,
    after: ListCursor | None = None,
    limit: int | None = None,
    sort: ListSort = _DEFAULT_SORT,
) -> list[ReleaseAnnotation]:
    """Releases in the chart window, one row each, with the list description filled in.

    The release scan is ``organization_id`` plus ``date_added``, then EXISTS into the
    project or project-environment through table. Deploy environment names are a
    second primary-key lookup, not a join and not a per-release query.

    Every release has type ``releases`` and is unpinned, so ``after`` moves only the
    ``(date_added, id)`` position. ``descending`` reads that pair newest first.
    ``limit`` keeps the SELECT from reading the rest of the window.
    """
    with traces.start_span(
        name="timeseries_annotations.list.releases",
        attributes={"sentry.op": "timeseries_annotations.list"},
    ) as span:
        rows = _release_rows(
            organization_id,
            project_ids,
            environment_ids,
            start,
            end,
            after=after,
            limit=limit,
            sort=sort,
        )
        environments = _deploy_environment_names(
            [row.last_deploy_id for row in rows if row.last_deploy_id is not None]
        )
        if span is not None:
            span.set_attribute("release_count", len(rows))
    return [_release_annotation(row, environments) for row in rows]


def _release_rows(
    organization_id: int,
    project_ids: Collection[int],
    environment_ids: Collection[int],
    start: datetime,
    end: datetime,
    *,
    after: ListCursor | None = None,
    limit: int | None = None,
    sort: ListSort = _DEFAULT_SORT,
) -> list[_ReleaseRow]:
    queryset = _releases_in_window(organization_id, project_ids, environment_ids, start, end)
    if after is not None:
        time_lookup = "date_added__lt" if sort.descending else "date_added__gt"
        id_lookup = "id__lt" if sort.descending else "id__gt"
        queryset = queryset.filter(
            Q(**{time_lookup: after.timestamp})
            | Q(date_added=after.timestamp, **{id_lookup: after.row_id})
        )
    if limit is not None:
        if sort.descending:
            queryset = queryset.order_by("-date_added", "-id")
        else:
            queryset = queryset.order_by("date_added", "id")
    rows = queryset.values(
        "id",
        "version",
        "date_added",
        "date_released",
        "commit_count",
        "authors",
        "last_deploy_id",
    )
    if limit is not None:
        rows = rows[:limit]
    return [
        _ReleaseRow(
            id=row["id"],
            version=row["version"],
            date_added=row["date_added"],
            date_released=row["date_released"],
            commit_count=row["commit_count"],
            authors=row["authors"],
            last_deploy_id=row["last_deploy_id"],
        )
        for row in rows
    ]


def _release_annotation(row: _ReleaseRow, environments: Mapping[int, str]) -> ReleaseAnnotation:
    deploy_id = row.last_deploy_id
    return ReleaseAnnotation(
        id=row.id,
        date_added=row.date_added,
        title=row.version,
        description=_release_description(
            row.version,
            environment=environments.get(deploy_id) if deploy_id is not None else None,
            date_released=row.date_released,
            commit_count=row.commit_count,
            authors=row.authors,
        ),
    )


def _releases_in_window(
    organization_id: int,
    project_ids: Collection[int],
    environment_ids: Collection[int],
    start: datetime,
    end: datetime,
) -> QuerySet[Release]:
    """One release row per match. A join would repeat a release that is in several projects."""
    queryset = Release.objects.filter(
        organization_id=organization_id,
        date_added__gte=start,
        date_added__lte=end,
    )
    if environment_ids:
        return queryset.filter(
            Exists(
                ReleaseProjectEnvironment.objects.filter(
                    release_id=OuterRef("id"),
                    project_id__in=project_ids,
                    environment_id__in=environment_ids,
                )
            )
        )
    return queryset.filter(
        Exists(
            ReleaseProject.objects.filter(
                release_id=OuterRef("id"),
                project_id__in=project_ids,
            )
        )
    )


def _deploy_environment_names(deploy_ids: Collection[int]) -> dict[int, str]:
    """Name of each deploy's environment. ``last_deploy_id`` is already on the release row."""
    if not deploy_ids:
        return {}
    environment_id_by_deploy = dict(
        Deploy.objects.filter(id__in=deploy_ids).values_list("id", "environment_id")
    )
    environment_ids = {
        environment_id
        for environment_id in environment_id_by_deploy.values()
        if environment_id is not None
    }
    if not environment_ids:
        return {}
    names = dict(Environment.objects.filter(id__in=environment_ids).values_list("id", "name"))
    return {
        deploy_id: names[environment_id]
        for deploy_id, environment_id in environment_id_by_deploy.items()
        if environment_id in names
    }


def _release_description(
    version: str,
    *,
    environment: str | None,
    date_released: datetime | None,
    commit_count: int | None,
    authors: Sequence[str] | None,
) -> str:
    """``Release '{short}' deployed to {environment}: {n} commit(s) by {m} author(s)``.

    Singular is only the count 1. With no deploy there is no environment name, so the
    sentence stays the created or finalized line.
    """
    short = _short_release_version(version)
    if environment:
        commits = _count_phrase(commit_count or 0, "commit", "commits")
        return (
            f"Release '{short}' deployed to {environment}: {commits} by "
            f"{_count_phrase(len(authors or ()), 'author', 'authors')}"
        )
    if date_released is not None:
        event = f"Release '{short}' finalized"
    else:
        event = f"Release '{short}' created"
    if not commit_count:
        return event
    commits = _count_phrase(commit_count, "commit", "commits")
    author_count = len(authors or ())
    if not author_count:
        return f"{event}: {commits}"
    return f"{event}: {commits} by {_count_phrase(author_count, 'author', 'authors')}"


def _short_release_version(version: str) -> str:
    """Same short form as the annotations list: relay's release description, else the raw version."""
    try:
        parsed = parse_release(version, json_loads=orjson.loads)
    except RelayError:
        return version
    description = parsed.get("description")
    if isinstance(description, str) and description:
        return description
    return version


def _count_phrase(count: int, singular: str, plural: str) -> str:
    noun = singular if count == 1 else plural
    return f"{count} {noun}"
