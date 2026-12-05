from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError
from django.utils import timezone

from sentry.models.organization import Organization, OrganizationStatus
from sentry.testutils.cases import TestCase
from sentry.timeseries_annotations.models import (
    AnnotationScope,
    AnnotationType,
    IntervalType,
    TimeseriesAnnotation,
)
from sentry.timeseries_annotations.service import (
    TimeseriesAnnotationData,
    bulk_close_region_outage_annotations,
    bulk_create_region_outage_annotations,
    create_timeseries_annotation,
)
from sentry.viewer_context import ActorId, ActorType


class CreateTimeseriesAnnotationTest(TestCase):
    def _data(self, **overrides: Any) -> TimeseriesAnnotationData:
        base: dict[str, Any] = dict(
            organization_id=self.organization.id,
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            description="Enabled legacy-browsers filter",
            start_timestamp=timezone.now(),
        )
        base.update(overrides)
        return TimeseriesAnnotationData(**base)

    def test_system_label_creator(self) -> None:
        annotation = create_timeseries_annotation(
            self._data(created_by_label="inbound_filter", tags={"filter": "legacy-browsers"})
        )
        assert annotation.created_by_label == "inbound_filter"
        assert annotation.created_by_id is None
        assert annotation.created_by_service_account_id is None
        assert annotation.updated_by_label == "inbound_filter"
        assert annotation.tags == {"filter": "legacy-browsers"}

    def test_user_creator(self) -> None:
        annotation = create_timeseries_annotation(
            self._data(created_by=ActorId(ActorType.USER, self.user.id))
        )
        assert annotation.created_by_id == self.user.id
        assert annotation.created_by_service_account_id is None
        assert annotation.created_by_label is None

    def test_from_model_round_trip(self) -> None:
        annotation = create_timeseries_annotation(
            self._data(
                scope=AnnotationScope.SPANS,
                created_by_label="statuspage",
                tags={"impact": "critical"},
            )
        )
        data = TimeseriesAnnotationData.from_model(annotation)
        assert data.id == annotation.id
        assert data.scope == AnnotationScope.SPANS
        assert data.annotation_type == AnnotationType.INBOUND_FILTER_CHANGE
        assert data.created_by_label == "statuspage"
        assert data.created_by is None
        assert data.date_added is not None

    def test_from_model_user_actor_round_trip(self) -> None:
        annotation = create_timeseries_annotation(
            self._data(created_by=ActorId(ActorType.USER, self.user.id))
        )
        data = TimeseriesAnnotationData.from_model(annotation)
        assert data.created_by == ActorId(ActorType.USER, self.user.id)

    def test_two_creators_rejected_by_db(self) -> None:
        # No service-layer guard: the at_most_one_creator constraint is the backstop.
        with pytest.raises(IntegrityError):
            create_timeseries_annotation(
                self._data(
                    created_by=ActorId(ActorType.USER, self.user.id),
                    created_by_label="inbound_filter",
                )
            )

    def test_range_annotation_stored(self) -> None:
        start = timezone.now()
        end = start + timedelta(hours=1)
        annotation = create_timeseries_annotation(
            self._data(
                interval_type=IntervalType.RANGE,
                start_timestamp=start,
                end_timestamp=end,
                annotation_type=AnnotationType.SENTRY_OUTAGE,
            )
        )
        assert annotation.interval_type == IntervalType.RANGE
        assert annotation.end_timestamp == end


class BulkCreateRegionOutageTest(TestCase):
    def _outage(self, **overrides: Any) -> TimeseriesAnnotationData:
        base: dict[str, Any] = dict(
            organization_id=self.organization.id,  # ignored by the fan-out
            annotation_type=AnnotationType.SENTRY_OUTAGE,
            description="Ingestion outage",
            start_timestamp=timezone.now(),
            interval_type=IntervalType.RANGE,
            created_by_label="firetower",
        )
        base.update(overrides)
        return TimeseriesAnnotationData(**base)

    def _active_ids(self) -> set[int]:
        # Touch self.organization so the lazy fixture org is counted alongside created ones.
        assert self.organization.id
        return set(
            Organization.objects.filter(status=OrganizationStatus.ACTIVE).values_list(
                "id", flat=True
            )
        )

    def test_fans_out_to_every_active_org(self) -> None:
        self.create_organization()
        self.create_organization()
        active_ids = self._active_ids()

        created = bulk_create_region_outage_annotations(self._outage())
        assert created == len(active_ids)

        rows = TimeseriesAnnotation.objects.filter(annotation_type=AnnotationType.SENTRY_OUTAGE)
        assert set(rows.values_list("organization_id", flat=True)) == active_ids
        assert all(r.created_by_label == "firetower" for r in rows)

    def test_close_sets_end_on_every_matching_open_row(self) -> None:
        self.create_organization()
        active_ids = self._active_ids()
        bulk_create_region_outage_annotations(self._outage(tags={"incident_id": "abc"}))
        # A different incident's open row must be left alone.
        bulk_create_region_outage_annotations(self._outage(tags={"incident_id": "other"}))

        end = timezone.now()
        closed = bulk_close_region_outage_annotations(
            incident_tags={"incident_id": "abc"},
            end_timestamp=end,
            updated_by_label="firetower",
        )
        assert closed == len(active_ids)

        abc_rows = TimeseriesAnnotation.objects.filter(tags__contains={"incident_id": "abc"})
        assert all(r.end_timestamp == end for r in abc_rows)
        assert all(r.updated_by_label == "firetower" for r in abc_rows)
        other_rows = TimeseriesAnnotation.objects.filter(tags__contains={"incident_id": "other"})
        assert all(r.end_timestamp is None for r in other_rows)

    def test_close_is_idempotent(self) -> None:
        bulk_create_region_outage_annotations(self._outage(tags={"incident_id": "abc"}))
        first = bulk_close_region_outage_annotations(
            incident_tags={"incident_id": "abc"},
            end_timestamp=timezone.now(),
            updated_by_label="firetower",
        )
        assert first >= 1
        # Rows are already closed, so a retried close matches nothing.
        assert (
            bulk_close_region_outage_annotations(
                incident_tags={"incident_id": "abc"},
                end_timestamp=timezone.now(),
                updated_by_label="firetower",
            )
            == 0
        )
