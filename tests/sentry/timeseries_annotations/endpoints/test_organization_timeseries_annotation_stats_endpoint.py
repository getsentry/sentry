from datetime import datetime

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.timeseries_annotations.models import AnnotationType, TimeseriesAnnotation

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
        self._annotation(annotation_type=AnnotationType.SENTRY_OUTAGE, start_timestamp=day3)
        self._release(days_ago=3, version="1.0.0")

        response = self.get_success_response(
            self.organization.slug, statsPeriod="7d", interval="1d"
        )

        by_bucket = {row["bucketStart"]: row for row in response.data}
        assert len(response.data) >= 7
        assert all(row["bucketEnd"] == row["bucketStart"] + _DAY for row in response.data)
        assert all("releases" in row and "inbound_filter_change" in row for row in response.data)

        b1 = by_bucket[_bucket_of(day1)]
        b3 = by_bucket[_bucket_of(day3)]
        assert b1["inbound_filter_change"] == 1
        assert b1["feature_flag_change"] == 1
        assert b1["sentry_outage"] == 0
        assert b1["releases"] == 0
        assert b3["sentry_outage"] == 1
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
