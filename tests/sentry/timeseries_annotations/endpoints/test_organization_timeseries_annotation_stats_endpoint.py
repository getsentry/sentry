from datetime import datetime, timedelta

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.timeseries_annotations.models import (
    AnnotationScope,
    AnnotationType,
    IntervalType,
    TimeseriesAnnotation,
)

_DAY = 86400


def _bucket_of(when: datetime, rollup: int = _DAY) -> int:
    epoch = int(when.timestamp())
    return epoch - (epoch % rollup)


@with_feature("organizations:timeseries-annotations")
class OrganizationTimeseriesAnnotationStatsEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-timeseries-annotations-stats"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def _annotation(self, **kwargs: object) -> TimeseriesAnnotation:
        values = dict(
            organization_id=self.organization.id,
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            description="x",
            start_timestamp=before_now(days=1),
            created_by_label="system",
        )
        values.update(kwargs)
        return TimeseriesAnnotation.objects.create(**values)

    def _release(self, days_ago: int, version: str) -> None:
        self.create_release(self.project, version=version, date_added=before_now(days=days_ago))

    def test_buckets_counts_by_category_with_zerofill(self) -> None:
        day1 = before_now(days=1)
        day3 = before_now(days=3)
        self._annotation(annotation_type=AnnotationType.INBOUND_FILTER_CHANGE, start_timestamp=day1)
        self._annotation(annotation_type=AnnotationType.FEATURE_FLAG_CHANGE, start_timestamp=day1)
        self._annotation(annotation_type=AnnotationType.INFRASTRUCTURE_CHANGE, start_timestamp=day3)
        self._release(days_ago=3, version="1.0.0")

        response = self.get_success_response(
            self.organization.slug, statsPeriod="7d", interval="1d"
        )

        by_bucket = {row["bucketStart"]: row for row in response.data}
        assert len(response.data) >= 7
        assert all(row["bucketEnd"] == row["bucketStart"] + _DAY for row in response.data)
        assert all("releases" in row and "inbound_filter_change" in row for row in response.data)
        assert all(row["pinned"] == [] for row in response.data)

        b1 = by_bucket[_bucket_of(day1)]
        b3 = by_bucket[_bucket_of(day3)]
        assert b1["inbound_filter_change"] == 1
        assert b1["feature_flag_change"] == 1
        assert b1["infrastructure_change"] == 0
        assert b1["releases"] == 0
        assert b3["infrastructure_change"] == 1
        assert b3["releases"] == 1

    def test_annotation_type_filter_limits_categories(self) -> None:
        self._annotation(
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE, start_timestamp=before_now(days=1)
        )
        self._release(days_ago=1, version="2.0.0")

        response = self.get_success_response(
            self.organization.slug,
            statsPeriod="7d",
            interval="1d",
            annotationType="releases",
        )

        row = response.data[0]
        assert "releases" in row
        assert "inbound_filter_change" not in row

    def test_release_counted_once_across_projects(self) -> None:
        other = self.create_project(organization=self.organization)
        self.create_release(
            self.project,
            version="3.0.0",
            date_added=before_now(days=1),
            additional_projects=[other],
        )

        response = self.get_success_response(
            self.organization.slug,
            statsPeriod="7d",
            interval="1d",
            annotationType="releases",
        )

        assert sum(row["releases"] for row in response.data) == 1

    def test_releases_scoped_to_environment(self) -> None:
        prod = self.create_environment(project=self.project, name="prod")
        staging = self.create_environment(project=self.project, name="staging")
        self.create_release(
            self.project, version="prod-1", date_added=before_now(days=1), environments=[prod]
        )
        self.create_release(
            self.project, version="staging-1", date_added=before_now(days=1), environments=[staging]
        )

        response = self.get_success_response(
            self.organization.slug,
            statsPeriod="7d",
            interval="1d",
            annotationType="releases",
            environment="prod",
        )

        assert sum(row["releases"] for row in response.data) == 1

    def test_returns_all_buckets_past_default_page(self) -> None:
        # 7d at 1h is 168 buckets; the whole series must come back on one page, not clamp to 100.
        response = self.get_success_response(
            self.organization.slug, statsPeriod="7d", interval="1h"
        )
        assert len(response.data) > 100

    def test_invalid_annotation_type(self) -> None:
        self.get_error_response(
            self.organization.slug,
            statsPeriod="7d",
            annotationType="not_a_type",
            status_code=400,
        )

    def test_feature_gate(self) -> None:
        with self.feature({"organizations:timeseries-annotations": False}):
            self.get_error_response(self.organization.slug, statsPeriod="7d", status_code=404)

    def test_scope_matches_only_that_value(self) -> None:
        when = before_now(days=1)
        selected = {
            label: self._annotation(scope=value, start_timestamp=when, pinned=True)
            for value, label in AnnotationScope.as_choices()
        }

        for label, annotation in selected.items():
            response = self.get_success_response(
                self.organization.slug, statsPeriod="7d", interval="1d", scope=label
            )
            assert sum(row["inbound_filter_change"] for row in response.data) == 1
            pinned = [row for bucket in response.data for row in bucket["pinned"]]
            assert [row["id"] for row in pinned] == [str(annotation.id)]
            assert pinned[0]["scope"] == label

    def test_repeated_scope_includes_each_listed_scope(self) -> None:
        when = before_now(days=1)
        spans = self._annotation(scope=AnnotationScope.SPANS, start_timestamp=when, pinned=True)
        global_ = self._annotation(scope=AnnotationScope.GLOBAL, start_timestamp=when, pinned=True)
        self._annotation(scope=AnnotationScope.LOGS, start_timestamp=when, pinned=True)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "statsPeriod": "7d",
                "interval": "1d",
                "scope": ["spans", "global"],
            },
        )

        assert sum(row["inbound_filter_change"] for row in response.data) == 2
        pinned_ids = {row["id"] for bucket in response.data for row in bucket["pinned"]}
        assert pinned_ids == {str(spans.id), str(global_.id)}

    def test_omitted_scope_includes_every_scope(self) -> None:
        when = before_now(days=1)
        for scope in AnnotationScope:
            self._annotation(scope=scope, start_timestamp=when)

        response = self.get_success_response(
            self.organization.slug, statsPeriod="7d", interval="1d"
        )

        assert sum(row["inbound_filter_change"] for row in response.data) == len(AnnotationScope)

    def test_invalid_scope(self) -> None:
        self.get_error_response(
            self.organization.slug,
            statsPeriod="7d",
            scope="not_a_scope",
            status_code=400,
        )

    def test_scope_does_not_filter_releases(self) -> None:
        when = before_now(days=1)
        self._annotation(scope=AnnotationScope.SPANS, start_timestamp=when, pinned=True)
        self._release(days_ago=1, version="scoped-1")

        response = self.get_success_response(
            self.organization.slug,
            statsPeriod="7d",
            interval="1d",
            scope="logs",
        )

        assert sum(row["releases"] for row in response.data) == 1
        assert sum(row["inbound_filter_change"] for row in response.data) == 0
        assert all(row["pinned"] == [] for row in response.data)

    def test_pinned_rows_sit_in_the_start_bucket(self) -> None:
        when = before_now(days=1)
        end = when + timedelta(hours=30)
        pinned = self._annotation(
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            interval_type=IntervalType.RANGE,
            scope=AnnotationScope.SPANS,
            start_timestamp=when,
            end_timestamp=end,
            pinned=True,
            title="Filter pinned",
            description="ingest stalled",
            created_by_label="statuspage",
        )
        pinned_later = self._annotation(
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            start_timestamp=when,
            pinned=True,
            title="Second pin",
            description="same bucket, later id",
        )
        self._annotation(
            annotation_type=AnnotationType.FEATURE_FLAG_CHANGE,
            start_timestamp=when,
            pinned=False,
            description="flag flipped",
        )

        response = self.get_success_response(
            self.organization.slug, statsPeriod="7d", interval="1d"
        )

        by_bucket = {row["bucketStart"]: row for row in response.data}
        bucket = by_bucket[_bucket_of(when)]
        assert bucket["inbound_filter_change"] == 2
        assert bucket["feature_flag_change"] == 1
        assert bucket["releases"] == 0
        assert [row["id"] for row in bucket["pinned"]] == [str(pinned.id), str(pinned_later.id)]

        row = bucket["pinned"][0]
        assert row["title"] == "Filter pinned"
        assert row["description"] == "ingest stalled"
        assert row["pinned"] is True
        assert row["annotationType"] == "inbound_filter_change"
        assert row["scope"] == "spans"
        assert row["intervalType"] == "range"
        assert row["severity"] == "low"
        assert row["organizationId"] == str(self.organization.id)
        assert row["projectId"] is None
        assert row["environmentId"] is None
        assert row["startTimestamp"] == pinned.start_timestamp
        assert row["endTimestamp"] == pinned.end_timestamp
        assert row["tags"] is None
        assert row["createdBy"] is None
        assert row["createdByLabel"] == "statuspage"
        assert "dateAdded" in row
        assert "dateUpdated" in row
        assert "rarityScore" not in row

        assert all(
            other["pinned"] == [] for start, other in by_bucket.items() if start != _bucket_of(when)
        )

    @with_feature("organizations:timeseries-annotations-expose-outages")
    def test_region_outage_counted_and_pinned(self) -> None:
        when = before_now(days=1)
        system_org = self.create_organization()
        system_sa = self.create_service_account(organization=system_org)
        outage = TimeseriesAnnotation.objects.create(
            organization_id=system_org.id,
            annotation_type=AnnotationType.SENTRY_OUTAGE,
            interval_type=IntervalType.RANGE,
            start_timestamp=when,
            end_timestamp=when + timedelta(hours=2),
            pinned=True,
            description="Sentry outage",
            tags={"incident": "INC-9"},
            created_by_service_account_id=system_sa.id,
        )
        with self.options({"timeseries-annotations.outage-service-account-id": system_sa.id}):
            response = self.get_success_response(
                self.organization.slug, statsPeriod="7d", interval="1d"
            )
        bucket = {row["bucketStart"]: row for row in response.data}[_bucket_of(when)]
        assert bucket["sentry_outage"] == 1
        row = next(r for r in bucket["pinned"] if r["id"] == str(outage.id))
        # Served under the reader's org, tags stripped.
        assert row["organizationId"] == str(self.organization.id)
        assert row["tags"] is None
