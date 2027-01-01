from contextlib import AbstractContextManager
from datetime import timedelta
from math import log1p
from unittest.mock import patch

from django.db import connections, router
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from sentry.models.deploy import Deploy
from sentry.models.release import Release
from sentry.service_accounts.models import ServiceAccountToken
from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode
from sentry.timeseries_annotations.models import (
    AnnotationScope,
    AnnotationType,
    IntervalType,
    Severity,
    TimeseriesAnnotation,
)
from sentry.utils.cache import cache


def _limited_sql(captured: CaptureQueriesContext, table: str, limit: int) -> list[str]:
    needle = f"LIMIT {limit}"
    matched: list[str] = []
    for query in captured.captured_queries:
        sql = query["sql"]
        start = sql.find(needle)
        if table not in sql or start < 0:
            continue
        after = start + len(needle)
        if after == len(sql) or not sql[after].isdigit():
            matched.append(sql)
    return matched


@with_feature("organizations:timeseries-annotations")
class OrganizationTimeseriesAnnotationEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-timeseries-annotations"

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

    def test_lists_point_in_window(self) -> None:
        inside = self._annotation(start_timestamp=before_now(days=1))
        self._annotation(start_timestamp=before_now(days=30))  # outside 14d window
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert [row["id"] for row in response.data] == [str(inside.id)]

    def test_range_spanning_window_included(self) -> None:
        # Starts before the window, ends after it: neither endpoint is inside, but it overlaps.
        spanning = self._annotation(
            interval_type=IntervalType.RANGE,
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            start_timestamp=before_now(days=40),
            end_timestamp=timezone.now() + timedelta(days=1),
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert [row["id"] for row in response.data] == [str(spanning.id)]

    def test_ongoing_range_included(self) -> None:
        ongoing = self._annotation(
            interval_type=IntervalType.RANGE,
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            start_timestamp=before_now(days=2),
            end_timestamp=None,
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert [row["id"] for row in response.data] == [str(ongoing.id)]

    def test_resolved_range_before_window_excluded(self) -> None:
        self._annotation(
            interval_type=IntervalType.RANGE,
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            start_timestamp=before_now(days=40),
            end_timestamp=before_now(days=30),
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert response.data == []

    def test_sorted_by_start_ascending(self) -> None:
        older = self._annotation(start_timestamp=before_now(days=5))
        newer = self._annotation(start_timestamp=before_now(days=1))
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert [row["id"] for row in response.data] == [str(older.id), str(newer.id)]

    def test_scope_filter(self) -> None:
        spans = self._annotation(scope=AnnotationScope.SPANS)
        self._annotation(scope=AnnotationScope.LOGS)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", scope="spans"
        )
        assert [row["id"] for row in response.data] == [str(spans.id)]

    def test_type_filter(self) -> None:
        flagged = self._annotation(annotation_type=AnnotationType.FEATURE_FLAG_CHANGE)
        self._annotation(annotation_type=AnnotationType.INBOUND_FILTER_CHANGE)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", annotationType="feature_flag_change"
        )
        assert [row["id"] for row in response.data] == [str(flagged.id)]

    def test_invalid_scope_is_400(self) -> None:
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", scope="bogus", status_code=400
        )

    def test_severity_filter(self) -> None:
        high = self._annotation(severity=Severity.HIGH)
        self._annotation(severity=Severity.LOW)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", severity="high"
        )
        assert [row["id"] for row in response.data] == [str(high.id)]

    def test_invalid_severity_is_400(self) -> None:
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", severity="bogus", status_code=400
        )

    def test_environment_filter_includes_env_wide(self) -> None:
        project = self.create_project(organization=self.organization)
        env = self.create_environment(project=project, name="prod")
        env_scoped = self._annotation(environment_id=env.id)
        env_wide = self._annotation(environment_id=None)
        self._annotation(environment_id=self.create_environment(project=project, name="dev").id)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", environment="prod"
        )
        assert {row["id"] for row in response.data} == {str(env_scoped.id), str(env_wide.id)}

    def test_unknown_environment_is_404(self) -> None:
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", environment="nope", status_code=404
        )

    def test_project_filter_includes_org_wide(self) -> None:
        project = self.create_project(organization=self.organization)
        project_scoped = self._annotation(project_id=project.id)
        org_wide = self._annotation(project_id=None)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", project=project.id
        )
        assert {row["id"] for row in response.data} == {str(project_scoped.id), str(org_wide.id)}

    def test_inaccessible_project_annotation_excluded(self) -> None:
        # Another member's private project the caller isn't on: its annotation must not leak,
        # but the org-wide one still shows.
        other_user = self.create_user()
        private_project = self.create_project(organization=self.organization, teams=[])
        self.create_team_membership(
            self.create_team(organization=self.organization), user=other_user
        )
        hidden = self._annotation(project_id=private_project.id)
        org_wide = self._annotation(project_id=None)
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        ids = {row["id"] for row in response.data}
        assert str(org_wide.id) in ids
        assert str(hidden.id) not in ids

    def test_serialized_shape(self) -> None:
        env = self.create_environment(
            project=self.create_project(organization=self.organization), name="prod"
        )
        annotation = self._annotation(
            scope=AnnotationScope.SPANS,
            severity=Severity.HIGH,
            environment_id=env.id,
            title="Legacy browsers filtered",
            tags={"filter": "legacy-browsers"},
            created_by_label="statuspage",
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = response.data[0]
        assert row["id"] == str(annotation.id)
        assert row["title"] == "Legacy browsers filtered"
        assert row["organizationId"] == str(self.organization.id)
        assert row["projectId"] is None
        assert row["environmentId"] == str(env.id)
        assert row["intervalType"] == "point"
        assert row["annotationType"] == "inbound_filter_change"
        assert row["scope"] == "spans"
        assert row["severity"] == "high"
        assert row["pinned"] is False
        assert row["tags"] == {"filter": "legacy-browsers"}
        assert row["createdBy"] is None
        assert row["createdByLabel"] == "statuspage"

    def test_serialized_pinned(self) -> None:
        annotation = self._annotation(pinned=True)
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(r for r in response.data if r["id"] == str(annotation.id))
        assert row["pinned"] is True

    def test_serialized_user_creator(self) -> None:
        annotation = self._annotation(created_by_label=None, created_by_id=self.user.id)
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(r for r in response.data if r["id"] == str(annotation.id))
        assert row["createdBy"] == {"type": "user", "id": str(self.user.id)}
        assert row["createdByLabel"] is None

    def test_excludes_expired_past_retention(self) -> None:
        # Request window reaches back a year, but 30d retention is what gates visibility.
        # Effective end is end_timestamp for a resolved range, else start_timestamp; an open
        # range dangling past retention is deleted, so it reads as expired too.
        fresh_point = self._annotation(start_timestamp=before_now(days=10))
        self._annotation(start_timestamp=before_now(days=40))  # expired on its start
        live_range = self._annotation(
            interval_type=IntervalType.RANGE,
            start_timestamp=before_now(days=40),
            end_timestamp=before_now(days=10),  # ended inside retention
        )
        self._annotation(
            interval_type=IntervalType.RANGE,
            start_timestamp=before_now(days=60),
            end_timestamp=before_now(days=40),  # ended before retention: expired
        )
        open_fresh = self._annotation(
            interval_type=IntervalType.RANGE,
            start_timestamp=before_now(days=5),
            end_timestamp=None,  # open, started inside retention
        )
        self._annotation(
            interval_type=IntervalType.RANGE,
            start_timestamp=before_now(days=50),
            end_timestamp=None,  # open and dangling past retention: expired
        )
        with self.options({"system.event-retention-days": 30}):
            response = self.get_success_response(
                self.organization.slug,
                start=before_now(days=365).isoformat(),
                end=timezone.now().isoformat(),
            )
        assert {row["id"] for row in response.data} == {
            str(fresh_point.id),
            str(live_range.id),
            str(open_fresh.id),
        }

    def test_attaches_rarity_without_changing_severity(self) -> None:
        cache.delete(f"ta:rarity-counts:v1:{self.organization.id}")
        rare = self._annotation(
            annotation_type=AnnotationType.CUSTOM,
            severity=Severity.LOW,
            start_timestamp=before_now(days=1),
        )
        for days_ago in (2, 3, 4, 5, 6):
            self._annotation(
                annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
                severity=Severity.HIGH,
                start_timestamp=before_now(days=days_ago),
            )
        common = self._annotation(
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            severity=Severity.HIGH,
            start_timestamp=before_now(hours=12),
        )

        with self.options({"system.event-retention-days": 90}):
            response = self.get_success_response(self.organization.slug, statsPeriod="14d")

        by_id = {row["id"]: row for row in response.data}
        rare_row = by_id[str(rare.id)]
        common_row = by_id[str(common.id)]

        assert rare_row["severity"] == "low"
        assert common_row["severity"] == "high"
        assert rare_row["rarityWindowDays"] == 90
        assert common_row["rarityWindowDays"] == 90
        assert rare_row["rarityScore"] == 1.0 / (1.0 + log1p(1))
        assert common_row["rarityScore"] == 1.0 / (1.0 + log1p(6))
        assert rare_row["rarityScore"] > common_row["rarityScore"]

    def test_rarity_uses_90d_baseline_not_chart_window(self) -> None:
        cache.delete(f"ta:rarity-counts:v1:{self.organization.id}")
        # One custom in the 14d chart window; five more custom outside 14d but inside 90d.
        in_chart = self._annotation(
            annotation_type=AnnotationType.CUSTOM,
            start_timestamp=before_now(days=1),
        )
        for days_ago in (20, 30, 40, 50, 60):
            self._annotation(
                annotation_type=AnnotationType.CUSTOM,
                start_timestamp=before_now(days=days_ago),
            )

        with self.options({"system.event-retention-days": 90}):
            response = self.get_success_response(self.organization.slug, statsPeriod="14d")

        assert [row["id"] for row in response.data] == [str(in_chart.id)]
        # Chart has one row, but rarity denominator counted all six in 90d.
        assert response.data[0]["rarityScore"] == 1.0 / (1.0 + log1p(6))
        assert response.data[0]["rarityWindowDays"] == 90

    def test_rarity_window_clamped_to_retention(self) -> None:
        cache.delete(f"ta:rarity-counts:v1:{self.organization.id}")
        self._annotation()
        with self.options({"system.event-retention-days": 30}):
            response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert response.data[0]["rarityWindowDays"] == 30

    def test_includes_release_as_a_point(self) -> None:
        created = before_now(days=1)
        release = self.create_release(
            self.project,
            version="frontend@8dbd0523db76",
            date_added=created,
            date_released=created,
        )
        release.update(commit_count=1, authors=["1", "2"])
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(item for item in response.data if item["annotationType"] == "releases")
        assert row == {
            "id": str(release.id),
            "organizationId": str(self.organization.id),
            "startTimestamp": release.date_added,
            "endTimestamp": None,
            "intervalType": "point",
            "annotationType": "releases",
            "pinned": False,
            "title": "frontend@8dbd0523db76",
            "description": "Release '8dbd0523db76' finalized: 1 commit by 2 authors",
            "dateAdded": release.date_added,
        }

    def test_release_finalized_description_without_commits(self) -> None:
        release = self.create_release(
            self.project,
            version="backend@1.2.0",
            date_added=before_now(days=1),
            date_released=before_now(days=1),
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(item for item in response.data if item["id"] == str(release.id))
        assert row["description"] == "Release '1.2.0' finalized"

    def test_release_created_description_without_commits(self) -> None:
        release = self.create_release(
            self.project, version="backend@1.2.0", date_added=before_now(days=1)
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(item for item in response.data if item["id"] == str(release.id))
        assert row["description"] == "Release '1.2.0' created"
        assert row["title"] == "backend@1.2.0"

    def test_release_description_commits_without_authors(self) -> None:
        release = self.create_release(
            self.project, version="backend@1.2.0", date_added=before_now(days=1)
        )
        release.update(commit_count=5, authors=[])
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(item for item in response.data if item["id"] == str(release.id))
        assert row["description"] == "Release '1.2.0' created: 5 commits"

    def test_release_description_uses_deploy_environment(self) -> None:
        environment = self.create_environment(project=self.project, name="prod")
        release = self.create_release(
            self.project, version="frontend@43a76e497425", date_added=before_now(days=1)
        )
        deploy = Deploy.objects.create(
            organization_id=self.organization.id,
            release=release,
            environment_id=environment.id,
        )
        release.update(last_deploy_id=deploy.id, commit_count=1, authors=["1"])
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(item for item in response.data if item["id"] == str(release.id))
        assert row["description"] == (
            "Release '43a76e497425' deployed to prod: 1 commit by 1 author"
        )

    def test_release_description_pluralizes_commits_and_authors(self) -> None:
        environment = self.create_environment(project=self.project, name="staging")
        release = self.create_release(
            self.project, version="pkg@aaaaaaaaaaaa", date_added=before_now(days=1)
        )
        deploy = Deploy.objects.create(
            organization_id=self.organization.id,
            release=release,
            environment_id=environment.id,
        )
        release.update(last_deploy_id=deploy.id, commit_count=4, authors=["1", "2"])
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(item for item in response.data if item["id"] == str(release.id))
        assert row["description"] == (
            "Release 'aaaaaaaaaaaa' deployed to staging: 4 commits by 2 authors"
        )

    def test_release_outside_window_excluded(self) -> None:
        self.create_release(self.project, version="old@1.0.0", date_added=before_now(days=30))
        inside = self.create_release(
            self.project, version="new@1.0.0", date_added=before_now(days=1)
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert [row["id"] for row in response.data if row["annotationType"] == "releases"] == [
            str(inside.id)
        ]

    def test_release_scoped_to_selected_project(self) -> None:
        other = self.create_project(organization=self.organization)
        visible = self.create_release(
            self.project, version="visible@1.0.0", date_added=before_now(days=1)
        )
        hidden = self.create_release(other, version="hidden@1.0.0", date_added=before_now(days=1))
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", project=self.project.id
        )
        ids = {row["id"] for row in response.data}
        assert str(visible.id) in ids
        assert str(hidden.id) not in ids

    def test_release_scoped_to_environment(self) -> None:
        prod = self.create_environment(project=self.project, name="prod")
        staging = self.create_environment(project=self.project, name="staging")
        prod_release = self.create_release(
            self.project,
            version="prod@1.0.0",
            date_added=before_now(days=1),
            environments=[prod],
        )
        self.create_release(
            self.project,
            version="staging@1.0.0",
            date_added=before_now(days=1),
            environments=[staging],
        )
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", environment="prod"
        )
        assert [row["id"] for row in response.data if row["annotationType"] == "releases"] == [
            str(prod_release.id)
        ]

    def test_release_on_multiple_projects_is_one_row(self) -> None:
        other = self.create_project(organization=self.organization)
        release = self.create_release(
            self.project,
            version="shared@1.0.0",
            date_added=before_now(days=1),
            additional_projects=[other],
        )
        response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert [row["id"] for row in response.data if row["annotationType"] == "releases"] == [
            str(release.id)
        ]

    def test_annotation_type_filter_excludes_releases(self) -> None:
        self.create_release(self.project, version="1.0.0", date_added=before_now(days=1))
        flagged = self._annotation(annotation_type=AnnotationType.FEATURE_FLAG_CHANGE)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", annotationType="feature_flag_change"
        )
        assert [row["id"] for row in response.data] == [str(flagged.id)]

    def test_annotation_type_releases_returns_only_releases(self) -> None:
        release = self.create_release(self.project, version="1.0.0", date_added=before_now(days=1))
        self._annotation()
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", annotationType="releases"
        )
        assert [row["id"] for row in response.data] == [str(release.id)]

    def test_scope_filter_keeps_releases(self) -> None:
        release = self.create_release(self.project, version="1.0.0", date_added=before_now(days=1))
        spans = self._annotation(scope=AnnotationScope.SPANS)
        self._annotation(scope=AnnotationScope.LOGS)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", scope="spans"
        )
        assert {row["id"] for row in response.data} == {str(spans.id), str(release.id)}

    def test_releases_paginate_with_annotations(self) -> None:
        older = self._annotation(start_timestamp=before_now(days=3))
        release = self.create_release(self.project, version="1.0.0", date_added=before_now(days=1))
        first = self.get_success_response(self.organization.slug, statsPeriod="14d", per_page=1)
        assert [row["id"] for row in first.data] == [str(older.id)]
        assert 'rel="next"' in first["Link"]
        second = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            per_page=1,
            cursor=self.get_cursor_headers(first)[1],
        )
        assert [row["id"] for row in second.data] == [str(release.id)]
        assert isinstance(second.data, list)

    def test_two_cursors_page_releases_without_rereading(self) -> None:
        annotation = self._annotation(start_timestamp=before_now(days=4))
        first_release = self.create_release(
            self.project, version="1.0.0", date_added=before_now(days=3)
        )
        second_release = self.create_release(
            self.project, version="1.1.0", date_added=before_now(days=2)
        )
        third_release = self.create_release(
            self.project, version="1.2.0", date_added=before_now(days=1)
        )
        connection = connections[router.db_for_read(Release)]
        with CaptureQueriesContext(connection) as first_queries:
            first = self.get_success_response(self.organization.slug, statsPeriod="14d", pageSize=2)
        assert [row["id"] for row in first.data["data"]] == [
            str(annotation.id),
            str(first_release.id),
        ]
        assert "annotationCursor" not in first.data
        assert "releaseCursor" in first.data
        assert _limited_sql(first_queries, "sentry_release", 2)
        assert _limited_sql(first_queries, "timeseries_annotations_timeseriesannotation", 2)

        with (
            CaptureQueriesContext(connection) as second_queries,
            patch(
                "sentry.timeseries_annotations.endpoints."
                "organization_timeseries_annotation_endpoint.get_annotations"
            ) as get_annotations,
        ):
            second = self.get_success_response(
                self.organization.slug,
                statsPeriod="14d",
                pageSize=2,
                releaseCursor=first.data["releaseCursor"],
            )
        assert get_annotations.call_count == 0
        assert [row["id"] for row in second.data["data"]] == [
            str(second_release.id),
            str(third_release.id),
        ]
        assert _limited_sql(second_queries, "sentry_release", 2)
        release_sql = " ".join(_limited_sql(second_queries, "sentry_release", 2))
        assert str(first_release.id) not in {row["id"] for row in second.data["data"]}
        assert (
            str(first_release.date_added.date()) in release_sql
            or str(first_release.id) in release_sql
        )

    def test_two_cursors_break_timestamp_ties_by_id(self) -> None:
        stamp = before_now(days=1)
        release = self.create_release(self.project, version="tie@1.0.0", date_added=stamp)
        annotation = self._annotation(start_timestamp=stamp)
        ordered = sorted(
            [
                (release.date_added, release.id, 1, str(release.id)),
                (annotation.start_timestamp, annotation.id, 0, str(annotation.id)),
            ]
        )
        first = self.get_success_response(self.organization.slug, statsPeriod="14d", pageSize=1)
        assert [row["id"] for row in first.data["data"]] == [ordered[0][3]]
        assert "annotationCursor" in first.data
        assert "releaseCursor" in first.data
        second = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            annotationCursor=first.data["annotationCursor"],
            releaseCursor=first.data["releaseCursor"],
        )
        assert [row["id"] for row in second.data["data"]] == [ordered[1][3]]

    def test_page_size_defaults_to_100(self) -> None:
        oldest = self._annotation(start_timestamp=before_now(days=3))
        middle = self._annotation(start_timestamp=before_now(days=2))
        newest = self._annotation(start_timestamp=before_now(days=1))
        first = self.get_success_response(self.organization.slug, statsPeriod="14d", pageSize=1)
        connection = connections[router.db_for_read(Release)]
        with CaptureQueriesContext(connection) as queries:
            second = self.get_success_response(
                self.organization.slug,
                statsPeriod="14d",
                annotationCursor=first.data["annotationCursor"],
            )
        assert [row["id"] for row in second.data["data"]] == [str(middle.id), str(newest.id)]
        assert str(oldest.id) not in {row["id"] for row in second.data["data"]}
        assert _limited_sql(queries, "timeseries_annotations_timeseriesannotation", 100)

    def test_page_size_caps_at_100(self) -> None:
        self._annotation()
        connection = connections[router.db_for_read(Release)]
        with CaptureQueriesContext(connection) as queries:
            response = self.get_success_response(
                self.organization.slug, statsPeriod="14d", pageSize=500
            )
        assert len(response.data["data"]) == 1
        assert _limited_sql(queries, "timeseries_annotations_timeseriesannotation", 100)
        assert not _limited_sql(queries, "timeseries_annotations_timeseriesannotation", 500)

    def test_two_cursors_empty_page_omits_both_cursors(self) -> None:
        response = self.get_success_response(self.organization.slug, statsPeriod="14d", pageSize=10)
        assert response.data == {"data": []}

    def test_rejects_invalid_page_size_and_cursor(self) -> None:
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", pageSize="nope", status_code=400
        )
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", pageSize=0, status_code=400
        )
        self.get_error_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=10,
            annotationCursor="not-a-cursor",
            status_code=400,
        )

    def test_pin_is_opt_in_and_pages_in_that_order(self) -> None:
        older = self._annotation(start_timestamp=before_now(days=5))
        middle = self._annotation(start_timestamp=before_now(days=3))
        pinned = self._annotation(start_timestamp=before_now(days=1), pinned=True)
        listed = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert [row["id"] for row in listed.data] == [
            str(older.id),
            str(middle.id),
            str(pinned.id),
        ]

        pinned_first = self.get_success_response(
            self.organization.slug, statsPeriod="14d", pin="pinned"
        )
        assert [row["id"] for row in pinned_first.data] == [
            str(pinned.id),
            str(older.id),
            str(middle.id),
        ]
        first = self.get_success_response(
            self.organization.slug, statsPeriod="14d", per_page=1, pin="pinned"
        )
        assert [row["id"] for row in first.data] == [str(pinned.id)]
        second = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            per_page=1,
            pin="pinned",
            cursor=self.get_cursor_headers(first)[1],
        )
        assert [row["id"] for row in second.data] == [str(older.id)]

        page = self.get_success_response(
            self.organization.slug, statsPeriod="14d", pageSize=1, pin="pinned"
        )
        assert [row["id"] for row in page.data["data"]] == [str(pinned.id)]
        assert page.data["annotationCursor"].startswith("1,")
        nxt = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            pin="pinned",
            annotationCursor=page.data["annotationCursor"],
        )
        assert [row["id"] for row in nxt.data["data"]] == [str(older.id)]
        last = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            pin="pinned",
            annotationCursor=nxt.data["annotationCursor"],
        )
        assert [row["id"] for row in last.data["data"]] == [str(middle.id)]

    def test_pinned_rows_keep_the_list_filters(self) -> None:
        self._annotation(pinned=True, scope=AnnotationScope.LOGS)
        spans = self._annotation(scope=AnnotationScope.SPANS)
        response = self.get_success_response(
            self.organization.slug, statsPeriod="14d", scope="spans", pin="pinned"
        )
        assert [row["id"] for row in response.data] == [str(spans.id)]

    def test_timestamp_descending_pages_without_skipping(self) -> None:
        older = self._annotation(start_timestamp=before_now(days=4))
        release = self.create_release(self.project, version="1.0.0", date_added=before_now(days=2))
        newer = self._annotation(start_timestamp=before_now(days=1))
        listed = self.get_success_response(
            self.organization.slug, statsPeriod="14d", sort="-timestamp"
        )
        assert [row["id"] for row in listed.data] == [
            str(newer.id),
            str(release.id),
            str(older.id),
        ]
        first = self.get_success_response(
            self.organization.slug, statsPeriod="14d", pageSize=1, sort="-timestamp"
        )
        assert [row["id"] for row in first.data["data"]] == [str(newer.id)]
        second = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            sort="-timestamp",
            annotationCursor=first.data["annotationCursor"],
            releaseCursor=first.data["releaseCursor"],
        )
        assert [row["id"] for row in second.data["data"]] == [str(release.id)]
        third = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            sort="-timestamp",
            releaseCursor=second.data["releaseCursor"],
            **(
                {"annotationCursor": second.data["annotationCursor"]}
                if "annotationCursor" in second.data
                else {}
            ),
        )
        assert [row["id"] for row in third.data["data"]] == [str(older.id)]

    def test_annotation_type_sort_pages_and_pin_is_separate(self) -> None:
        custom = self._annotation(
            annotation_type=AnnotationType.CUSTOM, start_timestamp=before_now(days=1)
        )
        inbound = self._annotation(
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            start_timestamp=before_now(days=4),
        )
        release = self.create_release(self.project, version="1.0.0", date_added=before_now(days=2))
        pinned = self._annotation(
            annotation_type=AnnotationType.SDK_UPDATE,
            start_timestamp=before_now(days=3),
            pinned=True,
        )
        listed = self.get_success_response(
            self.organization.slug, statsPeriod="14d", sort="annotationType"
        )
        assert [row["id"] for row in listed.data] == [
            str(custom.id),
            str(inbound.id),
            str(release.id),
            str(pinned.id),
        ]
        descending = self.get_success_response(
            self.organization.slug, statsPeriod="14d", sort="-annotationType"
        )
        assert [row["id"] for row in descending.data] == [
            str(pinned.id),
            str(release.id),
            str(inbound.id),
            str(custom.id),
        ]
        pinned_first = self.get_success_response(
            self.organization.slug, statsPeriod="14d", sort="annotationType", pin="pinned"
        )
        assert [row["id"] for row in pinned_first.data] == [
            str(pinned.id),
            str(custom.id),
            str(inbound.id),
            str(release.id),
        ]

        first = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            sort="annotationType",
            pin="pinned",
        )
        assert [row["id"] for row in first.data["data"]] == [str(pinned.id)]
        assert first.data["annotationCursor"].startswith("1,sdk_update,")
        second = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            sort="annotationType",
            pin="pinned",
            annotationCursor=first.data["annotationCursor"],
            releaseCursor=first.data["releaseCursor"],
        )
        assert [row["id"] for row in second.data["data"]] == [str(custom.id)]
        third = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            sort="annotationType",
            pin="pinned",
            annotationCursor=second.data["annotationCursor"],
            releaseCursor=second.data["releaseCursor"],
        )
        assert [row["id"] for row in third.data["data"]] == [str(inbound.id)]
        fourth = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            sort="annotationType",
            pin="pinned",
            annotationCursor=third.data["annotationCursor"],
            releaseCursor=third.data["releaseCursor"],
        )
        assert [row["id"] for row in fourth.data["data"]] == [str(release.id)]

    def test_timestamp_cursor_is_time_and_id(self) -> None:
        older = self._annotation(start_timestamp=before_now(days=3))
        newer = self._annotation(start_timestamp=before_now(days=1), pinned=True)
        first = self.get_success_response(self.organization.slug, statsPeriod="14d", pageSize=1)
        assert [row["id"] for row in first.data["data"]] == [str(older.id)]
        assert first.data["annotationCursor"].count(",") == 1
        second = self.get_success_response(
            self.organization.slug,
            statsPeriod="14d",
            pageSize=1,
            annotationCursor=first.data["annotationCursor"],
        )
        assert [row["id"] for row in second.data["data"]] == [str(newer.id)]

    def test_rejects_invalid_sort_and_pin(self) -> None:
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", sort="kind", status_code=400
        )
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", sort="-nope", status_code=400
        )
        self.get_error_response(
            self.organization.slug, statsPeriod="14d", pin="favorites", status_code=400
        )


@with_feature(
    [
        "organizations:timeseries-annotations",
        "organizations:timeseries-annotations-external-writes",
    ]
)
class CreateOrganizationTimeseriesAnnotationEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-timeseries-annotations"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def _payload(self, **kwargs: object) -> dict[str, object]:
        payload: dict[str, object] = dict(
            annotationType="custom",
            description="Deployed hotfix",
            startTimestamp=before_now(days=1).isoformat(),
        )
        payload.update(kwargs)
        return payload

    def test_creates_point_annotation(self) -> None:
        response = self.get_success_response(
            self.organization.slug, **self._payload(title="Prod deploy"), status_code=201
        )
        annotation = TimeseriesAnnotation.objects.get(id=response.data["id"])
        assert annotation.organization_id == self.organization.id
        assert annotation.annotation_type == AnnotationType.CUSTOM
        assert annotation.interval_type == IntervalType.POINT
        assert annotation.scope == AnnotationScope.GLOBAL
        assert annotation.severity == Severity.LOW
        assert annotation.pinned is False
        assert annotation.title == "Prod deploy"
        assert annotation.created_by_id == self.user.id
        assert response.data["createdBy"] == {"type": "user", "id": str(self.user.id)}
        assert response.data["pinned"] is False
        assert response.data["title"] == "Prod deploy"

    def test_title_defaults_to_empty(self) -> None:
        response = self.get_success_response(
            self.organization.slug, **self._payload(), status_code=201
        )
        annotation = TimeseriesAnnotation.objects.get(id=response.data["id"])
        assert annotation.title == ""
        assert response.data["title"] == ""

    def test_creates_pinned_annotation(self) -> None:
        response = self.get_success_response(
            self.organization.slug, **self._payload(pinned=True), status_code=201
        )
        annotation = TimeseriesAnnotation.objects.get(id=response.data["id"])
        assert annotation.pinned is True
        assert response.data["pinned"] is True

    def test_creates_range_annotation(self) -> None:
        start = before_now(days=2)
        end = before_now(days=1)
        response = self.get_success_response(
            self.organization.slug,
            **self._payload(
                intervalType="range",
                scope="spans",
                severity="high",
                startTimestamp=start.isoformat(),
                endTimestamp=end.isoformat(),
                tags={"region": "us"},
            ),
            status_code=201,
        )
        annotation = TimeseriesAnnotation.objects.get(id=response.data["id"])
        assert annotation.interval_type == IntervalType.RANGE
        assert annotation.end_timestamp is not None
        assert annotation.scope == AnnotationScope.SPANS
        assert annotation.severity == Severity.HIGH
        assert annotation.tags == {"region": "us"}

    def test_creates_open_range_annotation(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            **self._payload(
                intervalType="range",
                startTimestamp=before_now(days=1).isoformat(),
            ),
            status_code=201,
        )
        annotation = TimeseriesAnnotation.objects.get(id=response.data["id"])
        assert annotation.interval_type == IntervalType.RANGE
        assert annotation.end_timestamp is None

    def test_point_with_end_timestamp_is_400(self) -> None:
        self.get_error_response(
            self.organization.slug,
            **self._payload(
                intervalType="point",
                startTimestamp=before_now(days=2).isoformat(),
                endTimestamp=before_now(days=1).isoformat(),
            ),
            status_code=400,
        )
        assert not TimeseriesAnnotation.objects.exists()

    def test_equal_timestamps_without_range_become_a_point(self) -> None:
        at = before_now(days=1)
        response = self.get_success_response(
            self.organization.slug,
            **self._payload(
                startTimestamp=at.isoformat(),
                endTimestamp=at.isoformat(),
            ),
            status_code=201,
        )
        annotation = TimeseriesAnnotation.objects.get(id=response.data["id"])
        assert annotation.interval_type == IntervalType.POINT
        assert annotation.end_timestamp is None

    def test_range_with_equal_timestamps_is_400(self) -> None:
        at = before_now(days=1)
        self.get_error_response(
            self.organization.slug,
            **self._payload(
                intervalType="range",
                startTimestamp=at.isoformat(),
                endTimestamp=at.isoformat(),
            ),
            status_code=400,
        )
        assert not TimeseriesAnnotation.objects.exists()

    def test_scopes_annotation_to_project(self) -> None:
        project = self.create_project(organization=self.organization)
        response = self.get_success_response(
            self.organization.slug, **self._payload(projectId=project.id), status_code=201
        )
        assert TimeseriesAnnotation.objects.get(id=response.data["id"]).project_id == project.id

    def test_inaccessible_project_is_403(self) -> None:
        other_org = self.create_organization()
        foreign_project = self.create_project(organization=other_org)
        self.get_error_response(
            self.organization.slug, **self._payload(projectId=foreign_project.id), status_code=403
        )
        assert not TimeseriesAnnotation.objects.exists()

    def test_invalid_type_is_400(self) -> None:
        self.get_error_response(
            self.organization.slug, **self._payload(annotationType="bogus"), status_code=400
        )

    def test_end_before_start_is_400(self) -> None:
        self.get_error_response(
            self.organization.slug,
            **self._payload(
                startTimestamp=before_now(days=1).isoformat(),
                endTimestamp=before_now(days=2).isoformat(),
            ),
            status_code=400,
        )


@with_feature(
    [
        "organizations:timeseries-annotations",
        "organizations:timeseries-annotations-external-writes",
        "organizations:service-accounts",
    ]
)
class OutageAnnotationGateTest(APITestCase):
    endpoint = "sentry-api-0-organization-timeseries-annotations"

    def setUp(self) -> None:
        super().setUp()
        self.service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:write"]
        )
        self.url = reverse(
            self.endpoint,
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def _sa_token(self) -> str:
        token_str = generate_token(self.organization.slug, "https://test-region.sentry.io")
        stored = stored_token_fields(token_str)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            ServiceAccountToken.objects.create(
                service_account=self.service_account,
                organization_id=self.organization.id,
                name="ci",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=["org:write"],
                created_by=self.user,
            )
        return token_str

    def _outage_payload(self) -> dict[str, object]:
        return dict(
            annotationType="sentry_outage",
            intervalType="range",
            description="Sentry outage",
            startTimestamp=before_now(days=2).isoformat(),
            endTimestamp=before_now(days=1).isoformat(),
            tags={"incident": "INC-2000"},
        )

    def test_outage_service_account_creates_outage(self) -> None:
        token = self._sa_token()
        with self.options(
            {"timeseries-annotations.outage-service-account-id": self.service_account.id}
        ):
            response = self.client.post(
                self.url, self._outage_payload(), HTTP_AUTHORIZATION=f"Bearer {token}"
            )
        assert response.status_code == 201, response.content
        annotation = TimeseriesAnnotation.objects.get(id=response.data["id"])
        assert annotation.annotation_type == AnnotationType.SENTRY_OUTAGE
        assert annotation.tags == {"incident": "INC-2000"}
        # Forced on regardless of payload (which omits pinned, defaulting it False).
        assert annotation.pinned is True

    def test_other_service_account_is_rejected(self) -> None:
        token = self._sa_token()
        # Option points at a different account, so this SA is not the outage account.
        with self.options(
            {"timeseries-annotations.outage-service-account-id": self.service_account.id + 999}
        ):
            response = self.client.post(
                self.url, self._outage_payload(), HTTP_AUTHORIZATION=f"Bearer {token}"
            )
        assert response.status_code == 403, response.content
        assert not TimeseriesAnnotation.objects.exists()

    def test_user_cannot_create_outage(self) -> None:
        self.login_as(self.user)
        with self.options(
            {"timeseries-annotations.outage-service-account-id": self.service_account.id}
        ):
            self.get_error_response(
                self.organization.slug, method="post", **self._outage_payload(), status_code=403
            )
        assert not TimeseriesAnnotation.objects.exists()

    @with_feature("organizations:timeseries-annotations-expose-outages")
    def test_outage_tags_are_hidden_on_read(self) -> None:
        token = self._sa_token()
        with self.options(
            {"timeseries-annotations.outage-service-account-id": self.service_account.id}
        ):
            self.client.post(self.url, self._outage_payload(), HTTP_AUTHORIZATION=f"Bearer {token}")
            self.login_as(self.user)
            response = self.get_success_response(self.organization.slug)
        outage = next(row for row in response.data if row["annotationType"] == "sentry_outage")
        assert outage["tags"] is None

    def _system_outage(self, **kwargs: object) -> TimeseriesAnnotation:
        # An outage in a different ("Sentry system") org, created by the outage account.
        system_org = self.create_organization()
        system_sa = self.create_service_account(organization=system_org)
        values: dict[str, object] = dict(
            organization_id=system_org.id,
            annotation_type=AnnotationType.SENTRY_OUTAGE,
            interval_type=IntervalType.RANGE,
            description="Sentry outage",
            start_timestamp=before_now(days=2),
            end_timestamp=before_now(days=1),
            pinned=True,
            tags={"incident": "INC-2000"},
            created_by_service_account_id=system_sa.id,
        )
        values.update(kwargs)
        return TimeseriesAnnotation.objects.create(**values)

    def _outage_option(self, outage: TimeseriesAnnotation) -> AbstractContextManager[None]:
        return self.options(
            {
                "timeseries-annotations.outage-service-account-id": outage.created_by_service_account_id
            }
        )

    @with_feature("organizations:timeseries-annotations-expose-outages")
    def test_region_outage_is_read_by_other_org(self) -> None:
        outage = self._system_outage()
        self.login_as(self.user)
        with self._outage_option(outage):
            response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        row = next(r for r in response.data if r["id"] == str(outage.id))
        # Served under the reader's org id, with internal tags stripped.
        assert row["organizationId"] == str(self.organization.id)
        assert row["tags"] is None

    @with_feature("organizations:timeseries-annotations-expose-outages")
    def test_region_outage_from_other_account_not_surfaced(self) -> None:
        # An outage-typed row from any account other than the outage account stays put.
        outage = self._system_outage(created_by_service_account_id=self.service_account.id)
        self.login_as(self.user)
        with self.options({"timeseries-annotations.outage-service-account-id": 999999}):
            response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert all(r["id"] != str(outage.id) for r in response.data)

    def test_region_outage_hidden_without_flag(self) -> None:
        outage = self._system_outage()
        self.login_as(self.user)
        with self._outage_option(outage):
            response = self.get_success_response(self.organization.slug, statsPeriod="14d")
        assert all(r["id"] != str(outage.id) for r in response.data)

    @with_feature("organizations:timeseries-annotations-expose-outages")
    def test_region_outage_included_in_keyset_page(self) -> None:
        outage = self._system_outage()
        self.login_as(self.user)
        with self._outage_option(outage):
            response = self.get_success_response(
                self.organization.slug, statsPeriod="14d", pageSize=10
            )
        assert any(r["id"] == str(outage.id) for r in response.data["data"])

    def test_org_write_cannot_edit_region_outage(self) -> None:
        # An org-write caller must not resolve a Sentry outage row to update it.
        outage = TimeseriesAnnotation.objects.create(
            organization_id=self.organization.id,
            annotation_type=AnnotationType.SENTRY_OUTAGE,
            interval_type=IntervalType.RANGE,
            description="Sentry outage",
            start_timestamp=before_now(days=2),
            end_timestamp=before_now(days=1),
            pinned=True,
        )
        self.login_as(self.user)
        self.get_error_response(
            self.organization.slug,
            method="put",
            filters={"id": outage.id},
            description="tampered",
            status_code=404,
        )
        outage.refresh_from_db()
        assert outage.description == "Sentry outage"


@with_feature(
    [
        "organizations:timeseries-annotations",
        "organizations:timeseries-annotations-external-writes",
    ]
)
class UpdateOrganizationTimeseriesAnnotationEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-timeseries-annotations"
    method = "put"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def _range(self, **kwargs: object) -> TimeseriesAnnotation:
        values = dict(
            organization_id=self.organization.id,
            interval_type=IntervalType.RANGE,
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            description="outage",
            start_timestamp=before_now(days=2),
            end_timestamp=None,
            severity=Severity.LOW,
            tags={"region": "us"},
            created_by_label="statuspage",
        )
        values.update(kwargs)
        return TimeseriesAnnotation.objects.create(**values)

    def test_updates_the_matching_range(self) -> None:
        annotation = self._range()
        other = self._range(tags={"region": "eu"})
        end = before_now(days=1)
        response = self.get_success_response(
            self.organization.slug,
            filters={"id": annotation.id, "tags": {"region": "us"}},
            title="Outage resolved",
            description="resolved",
            severity="high",
            endTimestamp=end.isoformat(),
        )
        annotation.refresh_from_db()
        other.refresh_from_db()
        assert annotation.title == "Outage resolved"
        assert annotation.description == "resolved"
        assert annotation.severity == Severity.HIGH
        assert annotation.end_timestamp is not None
        assert annotation.interval_type == IntervalType.RANGE
        assert annotation.updated_by_id == self.user.id
        assert annotation.updated_by_label is None
        assert annotation.created_by_label == "statuspage"
        assert other.description == "outage"
        assert response.data["id"] == str(annotation.id)
        assert response.data["severity"] == "high"
        assert response.data["endTimestamp"] is not None

    def test_tags_filter_selects_one_range(self) -> None:
        annotation = self._range(tags={"region": "us", "source": "statuspage"})
        self.get_success_response(
            self.organization.slug,
            filters={"tags": {"region": "us"}},
            description="us resolved",
        )
        annotation.refresh_from_db()
        assert annotation.description == "us resolved"
        assert annotation.end_timestamp is None
        assert annotation.severity == Severity.LOW

    def test_null_end_reopens_range(self) -> None:
        annotation = self._range(end_timestamp=before_now(days=1))
        self.get_success_response(
            self.organization.slug,
            filters={"id": annotation.id},
            endTimestamp=None,
        )
        annotation.refresh_from_db()
        assert annotation.end_timestamp is None
        assert annotation.description == "outage"

    def test_no_match_is_404(self) -> None:
        annotation = self._range()
        self.get_error_response(
            self.organization.slug,
            filters={"id": annotation.id, "tags": {"region": "eu"}},
            description="nope",
            status_code=404,
        )
        annotation.refresh_from_db()
        assert annotation.description == "outage"

    def test_two_matches_is_409(self) -> None:
        self._range(tags={"region": "us"})
        self._range(tags={"region": "us", "source": "statuspage"})
        self.get_error_response(
            self.organization.slug,
            filters={"tags": {"region": "us"}},
            description="nope",
            status_code=409,
        )
        assert not TimeseriesAnnotation.objects.filter(description="nope").exists()

    def test_point_is_not_updated(self) -> None:
        point = self._range(interval_type=IntervalType.POINT, tags={"region": "us"})
        self.get_error_response(
            self.organization.slug,
            filters={"id": point.id},
            description="nope",
            status_code=404,
        )
        point.refresh_from_db()
        assert point.description == "outage"

    def test_other_organization_is_404(self) -> None:
        other = self.create_organization()
        annotation = self._range(organization_id=other.id)
        self.get_error_response(
            self.organization.slug,
            filters={"id": annotation.id},
            description="nope",
            status_code=404,
        )
        annotation.refresh_from_db()
        assert annotation.description == "outage"

    def test_inaccessible_project_is_404(self) -> None:
        other_user = self.create_user()
        private_project = self.create_project(organization=self.organization, teams=[])
        self.create_team_membership(
            self.create_team(organization=self.organization), user=other_user
        )
        hidden = self._range(project_id=private_project.id)
        self.get_error_response(
            self.organization.slug,
            filters={"id": hidden.id},
            description="nope",
            status_code=404,
        )
        hidden.refresh_from_db()
        assert hidden.description == "outage"

    def test_end_before_start_is_400(self) -> None:
        annotation = self._range(start_timestamp=before_now(days=1))
        response = self.get_error_response(
            self.organization.slug,
            filters={"id": annotation.id},
            endTimestamp=before_now(days=2).isoformat(),
            status_code=400,
        )
        assert response.data["detail"] == "endTimestamp must be at or after startTimestamp"
        annotation.refresh_from_db()
        assert annotation.end_timestamp is None

    def test_empty_filters_is_400(self) -> None:
        self.get_error_response(
            self.organization.slug, filters={}, description="nope", status_code=400
        )

    def test_no_changes_is_400(self) -> None:
        annotation = self._range()
        self.get_error_response(
            self.organization.slug, filters={"id": annotation.id}, status_code=400
        )
