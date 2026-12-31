from __future__ import annotations

from typing import Any

import pytest

from sentry.issue_detection.detectors.slow_db_query_detector import SlowDBQueryDetector
from sentry.issue_detection.performance_detection import (
    get_detection_settings,
    run_detector_on_data,
)
from sentry.issue_detection.performance_problem import PerformanceProblem
from sentry.issues.grouptype import PerformanceSlowDBQueryGroupType
from sentry.models.options.project_option import ProjectOption
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.issue_detection.event_generators import create_event, create_span, get_event


@pytest.mark.django_db
class SlowDBQueryDetectorTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._settings = get_detection_settings()

    def find_problems(self, event: dict[str, Any]) -> list[PerformanceProblem]:
        detector = SlowDBQueryDetector(self._settings[SlowDBQueryDetector.settings_key], event)
        run_detector_on_data(detector, event)
        return list(detector.stored_problems.values())

    def test_calls_detect_slow_span(self) -> None:
        no_slow_span_event = create_event([create_span("db", 499.0)] * 1)
        slow_not_allowed_op_span_event = create_event([create_span("random", 1001.0, "example")])
        slow_span_event = create_event([create_span("db", 1001.0)] * 1)

        assert self.find_problems(no_slow_span_event) == []
        assert self.find_problems(slow_not_allowed_op_span_event) == []
        assert self.find_problems(slow_span_event) == [
            PerformanceProblem(
                fingerprint="1-1001-da39a3ee5e6b4b0d3255bfef95601890afd80709",
                op="db",
                desc="SELECT count() FROM table WHERE id = %s",
                type=PerformanceSlowDBQueryGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["bbbbbbbbbbbbbbbb"],
                evidence_data={
                    "op": "db",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["bbbbbbbbbbbbbbbb"],
                },
                evidence_display=[],
            )
        ]

    def test_skip_queries_without_select(self) -> None:
        event = create_event([create_span("db", 100000.0, "DELETE FROM table WHERE id = %s")] * 1)
        assert self.find_problems(event) == []

    def test_calls_slow_span_threshold(self) -> None:
        http_span_event = create_event(
            [create_span("http.client", 1001.0, "http://example.com")] * 1
        )
        db_span_event = create_event([create_span("db.query", 1001.0)] * 1)

        assert self.find_problems(http_span_event) == []
        assert self.find_problems(db_span_event) == [
            PerformanceProblem(
                fingerprint="1-1001-da39a3ee5e6b4b0d3255bfef95601890afd80709",
                op="db.query",
                desc="SELECT count() FROM table WHERE id = %s",
                type=PerformanceSlowDBQueryGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["bbbbbbbbbbbbbbbb"],
                evidence_data={
                    "op": "db.query",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["bbbbbbbbbbbbbbbb"],
                },
                evidence_display=[],
            )
        ]

    def test_detects_slow_span_in_solved_n_plus_one_query(self) -> None:
        n_plus_one_event = get_event("slow-db/solved-n-plus-one-in-django-index-view")

        assert self.find_problems(n_plus_one_event) == [
            PerformanceProblem(
                fingerprint="1-1001-d02c8b2fd92a2d72011671feda429fa8ce2ac00f",
                op="db",
                desc="\n                SELECT VERSION(),\n                       @@sql_mode,\n                       @@default_storage_engine,\n                       @@sql_auto_is_null,\n                       @@lower_case_table_names,\n                       CONVERT_TZ('2001-01-01 01:00:00', 'UTC', 'UTC') IS NOT NULL\n            ",
                type=PerformanceSlowDBQueryGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["a05754d3fde2db29"],
                evidence_data={
                    "op": "db",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["a05754d3fde2db29"],
                },
                evidence_display=[],
            )
        ]

    def test_skips_truncated_queries(self) -> None:
        slow_span_event_with_truncated_query = create_event(
            [create_span("db", 1005, "SELECT `product`.`id` FROM `products` ...")] * 1
        )
        slow_span_event = create_event(
            [create_span("db", 1005, "SELECT `product`.`id` FROM `products`")] * 1
        )

        assert self.find_problems(slow_span_event_with_truncated_query) == []
        assert self.find_problems(slow_span_event) == [
            PerformanceProblem(
                fingerprint="1-1001-da39a3ee5e6b4b0d3255bfef95601890afd80709",
                op="db",
                desc="SELECT `product`.`id` FROM `products`",
                type=PerformanceSlowDBQueryGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["bbbbbbbbbbbbbbbb"],
                evidence_data={
                    "op": "db",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["bbbbbbbbbbbbbbbb"],
                },
                evidence_display=[],
            )
        ]

    def test_fingerprint_ignores_select_list_with_span_group(self) -> None:
        span = create_span("db", 1001.0, "SELECT id, name FROM users WHERE id = %s", hash="a")
        span_with_new_column = create_span(
            "db", 1001.0, "SELECT id, name, email FROM users WHERE id = %s", hash="b"
        )
        # Transaction event spans carry Relay's span group in `sentry_tags`, and segment spans in
        # the `sentry.group` attribute, which the shim event moves into `data`.
        span["sentry_tags"] = {"group": "3333333333333333"}
        span_with_new_column["data"] = {"sentry.group": "3333333333333333"}

        [problem] = self.find_problems(create_event([span]))
        [problem_with_new_column] = self.find_problems(create_event([span_with_new_column]))
        assert problem.fingerprint != problem_with_new_column.fingerprint

        with override_options({"performance.issues.db.fingerprint-use-span-group": True}):
            [problem] = self.find_problems(create_event([span]))
            [problem_with_new_column] = self.find_problems(create_event([span_with_new_column]))
        assert problem.fingerprint == problem_with_new_column.fingerprint

    def test_fingerprint_falls_back_to_span_hash_without_span_group(self) -> None:
        event = create_event([create_span("db", 1001.0, hash="a")])
        [problem] = self.find_problems(event)

        with override_options({"performance.issues.db.fingerprint-use-span-group": True}):
            [problem_with_option] = self.find_problems(event)
        assert problem_with_option.fingerprint == problem.fingerprint

    def test_respects_project_option(self) -> None:
        project = self.create_project()
        slow_span_event = create_event(
            [create_span("db", 1005, "SELECT `product`.`id` FROM `products`")] * 1
        )
        slow_span_event["project_id"] = project.id

        settings = get_detection_settings(project)
        detector = SlowDBQueryDetector(settings[SlowDBQueryDetector.settings_key], slow_span_event)

        assert detector.is_creation_allowed()

        ProjectOption.objects.set_value(
            project=project,
            key="sentry:performance_issue_settings",
            value={"slow_db_queries_detection_enabled": False},
        )

        settings = get_detection_settings(project)
        detector = SlowDBQueryDetector(settings[SlowDBQueryDetector.settings_key], slow_span_event)

        assert not detector.is_creation_allowed()
