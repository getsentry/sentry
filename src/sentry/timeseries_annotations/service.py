from __future__ import annotations

import dataclasses
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import sentry_sdk
from django.utils import timezone

from sentry.models.organization import Organization, OrganizationStatus
from sentry.timeseries_annotations.models import (
    AnnotationScope,
    AnnotationType,
    IntervalType,
    Severity,
    TimeseriesAnnotation,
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
    with sentry_sdk.start_span(name="timeseries_annotations.bulk_create_region_outage") as span:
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
    with sentry_sdk.start_span(name="timeseries_annotations.bulk_close_region_outage") as span:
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
