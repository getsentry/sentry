from __future__ import annotations

from typing import Any

import pytest

from sentry.issue_detection.detectors.consecutive_http_detector import ConsecutiveHTTPSpanDetector
from sentry.issue_detection.performance_detection import (
    get_detection_settings,
    run_detector_on_data,
)
from sentry.issue_detection.performance_problem import PerformanceProblem
from sentry.issues.grouptype import PerformanceConsecutiveHTTPQueriesGroupType
from sentry.models.options.project_option import ProjectOption
from sentry.spans.grouping.strategy.base import Span
from sentry.testutils.cases import TestCase
from sentry.testutils.issue_detection.event_generators import (
    create_event,
    create_span,
    modify_span_start,
)

MIN_SPAN_DURATION = 900  # ms


@pytest.mark.django_db
class ConsecutiveHTTPSpansDetectorTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._settings = get_detection_settings()

    def find_problems(self, event: dict[str, Any]) -> list[PerformanceProblem]:
        detector = ConsecutiveHTTPSpanDetector(
            self._settings[ConsecutiveHTTPSpanDetector.settings_key], event
        )
        run_detector_on_data(detector, event)
        return list(detector.stored_problems.values())

    def create_issue_spans(self, span_duration: int = 2000) -> list[Span]:
        spans = [
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint1", "hash1"
            ),
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint2", "hash2"
            ),
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint3", "hash3"
            ),
        ]
        spans = [
            modify_span_start(span, span_duration * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap

        return spans

    def create_issue_event(self, span_duration: int = 2000) -> dict[str, Any]:
        spans = self.create_issue_spans(span_duration)
        return create_event(spans)

    def test_detects_consecutive_http_issue(self) -> None:
        event = self.create_issue_event()
        problems = self.find_problems(event)

        assert problems == [
            PerformanceProblem(
                fingerprint="1-1009-00b8644b56309c8391aa365783145162ab9c589a",
                op="http",
                desc="GET /api/0/organizations/endpoint1",
                type=PerformanceConsecutiveHTTPQueriesGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=[
                    "bbbbbbbbbbbbbbbb",
                    "bbbbbbbbbbbbbbbb",
                    "bbbbbbbbbbbbbbbb",
                ],
                evidence_data={
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": [
                        "bbbbbbbbbbbbbbbb",
                        "bbbbbbbbbbbbbbbb",
                        "bbbbbbbbbbbbbbbb",
                    ],
                    "op": "http",
                },
                evidence_display=[],
            )
        ]

    def test_does_not_detects_consecutive_http_issue_low_time_saved(self) -> None:
        spans = [  # min time saved by parallelizing is 2s
            create_span("http.client", 1000, "GET /api/0/organizations/endpoint1", "hash1"),
            create_span("http.client", 1000, "GET /api/0/organizations/endpoint2", "hash2"),
            create_span("http.client", 1000, "GET /api/0/organizations/endpoint3", "hash3"),
        ]
        spans = [
            modify_span_start(span, 1000 * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap
        problems = self.find_problems(create_event(spans))

        assert len(problems) == 1

        spans = [  # min time saved by parallelizing is 1s
            create_span("http.client", 500, "GET /api/0/organizations/endpoint1", "hash1"),
            create_span("http.client", 500, "GET /api/0/organizations/endpoint2", "hash2"),
            create_span("http.client", 1000, "GET /api/0/organizations/endpoint3", "hash3"),
        ]
        spans = [
            modify_span_start(span, 1000 * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap

        problems = self.find_problems(create_event(spans))

        assert problems == []

    def test_does_not_detect_consecutive_http_issue_with_frontend_events(self) -> None:
        event = {
            **self.create_issue_event(),
            "sdk": {"name": "sentry.javascript.browser"},
        }
        problems = self.find_problems(event)
        assert problems == []

    def test_does_not_detect_consecutive_http_issue_with_low_count(self) -> None:
        spans = [  # all thresholds are exceeded, except count
            create_span("http.client", 3000, "GET /api/0/organizations/endpoint1", "hash1"),
            create_span("http.client", 3000, "GET /api/0/organizations/endpoint2", "hash2"),
        ]
        spans = [
            modify_span_start(span, 3000 * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap
        problems = self.find_problems(create_event(spans))

        assert problems == []

    def test_detects_consecutive_http_issue_with_trailing_low_duration_span(self) -> None:
        spans = [
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint1", "hash1"
            ),  # all thresholds are exceeded.
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint2", "hash2"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint3", "hash3"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint4", "hash4"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint5", "hash5"
            ),
        ]
        spans = [
            modify_span_start(span, MIN_SPAN_DURATION * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap
        problems = self.find_problems(create_event(spans))

        assert len(problems) == 1

        spans = [
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint1", "hash1"
            ),  # some spans with low durations, all other thresholds are exceeded.
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint2", "hash2"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint3", "hash3"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint4", "hash4"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint5", "hash5"
            ),
            create_span("http.client", 400, "GET /api/0/organizations/endpoint6", "hash6"),
        ]
        spans = [
            modify_span_start(span, MIN_SPAN_DURATION * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap
        problems = self.find_problems(create_event(spans))

        assert len(problems) == 1

    def test_does_not_detect_consecutive_http_issue_with_low_duration_spans(self) -> None:
        spans = [
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint1", "hash1"
            ),  # all thresholds are exceeded.
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint2", "hash2"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint3", "hash3"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint4", "hash4"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint5", "hash5"
            ),
        ]
        spans = [
            modify_span_start(span, MIN_SPAN_DURATION * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap
        problems = self.find_problems(create_event(spans))

        assert len(problems) == 1

        spans = [
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint1", "hash1"
            ),  # some spans with low durations, all other thresholds are exceeded.
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint2", "hash2"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint3", "hash3"
            ),
            create_span("http.client", 400, "GET /api/0/organizations/endpoint4", "hash4"),
            create_span("http.client", 400, "GET /api/0/organizations/endpoint5", "hash5"),
            create_span("http.client", 400, "GET /api/0/organizations/endpoint5", "hash5"),
        ]
        spans = [
            modify_span_start(span, MIN_SPAN_DURATION * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap
        problems = self.find_problems(create_event(spans))

        assert problems == []

    def test_detects_consecutive_http_issue_with_low_duration_spans(self) -> None:
        spans = [
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint1", "hash1"
            ),  # spans with low durations, but min_time_saved
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint2", "hash2"
            ),  # exceeds threshold
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint3", "hash3"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint4", "hash4"
            ),
            create_span(
                "http.client", MIN_SPAN_DURATION, "GET /api/0/organizations/endpoint5", "hash5"
            ),
        ]
        spans = [
            modify_span_start(span, MIN_SPAN_DURATION * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap
        problems = self.find_problems(create_event(spans))

        assert len(problems) == 1

    def test_detects_consecutive_with_non_http_between_http_spans(self) -> None:
        spans = self.create_issue_spans()

        spans.insert(
            1, modify_span_start(create_span("resource.script", 500, "/static/js/bundle.js"), 2000)
        )

        event = create_event(spans)

        problems = self.find_problems(event)

        assert problems == [
            PerformanceProblem(
                fingerprint="1-1009-00b8644b56309c8391aa365783145162ab9c589a",
                op="http",
                desc="GET /api/0/organizations/endpoint1",
                type=PerformanceConsecutiveHTTPQueriesGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=[
                    "bbbbbbbbbbbbbbbb",
                    "bbbbbbbbbbbbbbbb",
                    "bbbbbbbbbbbbbbbb",
                ],
                evidence_data={
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": [
                        "bbbbbbbbbbbbbbbb",
                        "bbbbbbbbbbbbbbbb",
                        "bbbbbbbbbbbbbbbb",
                    ],
                    "op": "http",
                },
                evidence_display=[],
            )
        ]

    def test_does_not_detect_nextjs_asset(self) -> None:
        span_duration = 2000  # ms
        spans = [
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint1", "hash1"
            ),
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint2", "hash2"
            ),
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint3", "hash3"
            ),
        ]
        spans = [modify_span_start(span, span_duration * spans.index(span)) for span in spans]

        assert len(self.find_problems(create_event(spans))) == 1

        spans[0] = modify_span_start(
            create_span("http.client", 2000, "GET /_next/static/css/file-hash-abc.css", "hash4"),
            0,
        )

        assert self.find_problems(create_event(spans)) == []

    def test_does_not_detect_with_high_duration_between_spans(self) -> None:
        span_duration = 2000
        spans = [
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint1", "hash1"
            ),
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint2", "hash2"
            ),
            create_span(
                "http.client", span_duration, "GET /api/0/organizations/endpoint3", "hash3"
            ),
        ]

        spans = [
            modify_span_start(span, (10000 + span_duration) * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap

        assert self.find_problems(create_event(spans)) == []

    def test_fingerprints_match_with_duplicate_http(self) -> None:
        span_duration = 2000
        spans = [
            create_span("http.client", span_duration, "GET /api/endpoint1", "hash1"),
            create_span("http.client", span_duration, "GET /api/endpoint2", "hash2"),
            create_span("http.client", span_duration, "GET /api/endpoint3", "hash3"),
        ]

        spans = [
            modify_span_start(span, span_duration * spans.index(span)) for span in spans
        ]  # ensure spans don't overlap

        problem_1 = self.find_problems(create_event(spans))[0]

        spans.append(
            modify_span_start(
                create_span("http.client", span_duration, "GET /api/endpoint3", "hash3"), 6000
            )
        )

        problem_2 = self.find_problems(create_event(spans))[0]

        assert problem_2.fingerprint == "1-1009-515a42c2614f98fa886b6d9ad1ddfe1929329f53"
        assert problem_1.fingerprint == problem_2.fingerprint

    def create_graphql_spans(self, span_data: list[dict[str, str]]) -> list[Span]:
        span_duration = 2000
        url = "https://api.example.com/graphql"
        return [
            modify_span_start(
                create_span(
                    "http.client", span_duration, f"POST {url}", f"hash{i}", {"url": url, **data}
                ),
                span_duration * i,
            )
            for i, data in enumerate(span_data)
        ]

    def test_fingerprint_unchanged_for_graphql_spans_without_operation(self) -> None:
        spans = self.create_graphql_spans([{}, {}, {}])

        [problem] = self.find_problems(create_event(spans))

        assert problem.fingerprint == "1-1009-370387a28101c54732aba985d8fe5d432377a671"

    def test_fingerprints_differ_for_different_graphql_operations(self) -> None:
        query_heartbeat = {"graphql.operation.name": "Heartbeat", "graphql.operation.type": "query"}
        query_issues = {"graphql.operation.name": "RepoIssues", "graphql.operation.type": "query"}
        mutation_heartbeat = {
            "graphql.operation.name": "Heartbeat",
            "graphql.operation.type": "mutation",
        }
        persisted_heartbeat = {"graphql.operation.name": "Heartbeat"}

        fingerprints = {
            self.find_problems(create_event(self.create_graphql_spans([data] * 3)))[0].fingerprint
            for data in [query_heartbeat, query_issues, mutation_heartbeat, persisted_heartbeat, {}]
        }

        assert len(fingerprints) == 5

    def test_fingerprints_match_for_same_graphql_operations(self) -> None:
        query_issues = {"graphql.operation.name": "RepoIssues", "graphql.operation.type": "query"}
        mutation_close = {
            "graphql.operation.name": "CloseIssue",
            "graphql.operation.type": "mutation",
        }

        [problem_1] = self.find_problems(
            create_event(self.create_graphql_spans([query_issues, mutation_close, query_issues]))
        )
        [problem_2] = self.find_problems(
            create_event(
                self.create_graphql_spans(
                    [mutation_close, query_issues, mutation_close, query_issues]
                )
            )
        )

        assert problem_1.fingerprint == problem_2.fingerprint

    def test_respects_project_option(self) -> None:
        project = self.create_project()
        event = self.create_issue_event()

        settings = get_detection_settings(project)
        detector = ConsecutiveHTTPSpanDetector(
            settings[ConsecutiveHTTPSpanDetector.settings_key], event
        )

        assert detector.is_creation_allowed()

        ProjectOption.objects.set_value(
            project=project,
            key="sentry:performance_issue_settings",
            value={"consecutive_http_spans_detection_enabled": False},
        )

        settings = get_detection_settings(project)
        detector = ConsecutiveHTTPSpanDetector(
            settings[ConsecutiveHTTPSpanDetector.settings_key], event
        )

        assert not detector.is_creation_allowed()

    def test_ignores_spans_with_scrubbed_hostname(self) -> None:
        span_duration = 2000
        normal_hostname_spans: list[Span] = []
        scrubbed_hostname_spans: list[Span] = []

        for hostname, span_list in [
            ("dogs.are.great", normal_hostname_spans),
            ("[Filtered]", scrubbed_hostname_spans),
        ]:
            for i in range(0, 4):
                span = create_span(
                    "http.client", span_duration, f"GET https://{hostname}/dogs/dog_{i}", f"hash{i}"
                )
                modify_span_start(span, i * span_duration)
                span_list.append(span)

        normal_hostname_problems = self.find_problems(create_event(normal_hostname_spans))
        scrubbed_hostname_problems = self.find_problems(create_event(scrubbed_hostname_spans))

        # Only the non-scrubbed hostname spans are used to find a problem
        assert len(normal_hostname_problems) == 1
        assert len(scrubbed_hostname_problems) == 0

    def test_does_not_ignore_spans_with_scrubbed_path(self) -> None:
        span_duration = 2000
        normal_path_spans: list[Span] = []
        scrubbed_path_spans: list[Span] = []

        for path_part, span_list in [
            ("dogs", normal_path_spans),
            ("[Filtered]", scrubbed_path_spans),
        ]:
            for i in range(0, 4):
                span = create_span(
                    "http.client",
                    span_duration,
                    f"GET https://dogs.are.great/{path_part}/dog_{i}",
                    f"hash{i}",
                )
                modify_span_start(span, i * span_duration)
                span_list.append(span)

        normal_path_problems = self.find_problems(create_event(normal_path_spans))
        scrubbed_path_problems = self.find_problems(create_event(scrubbed_path_spans))

        # Problems are detected whether or not the path has been scrubbed
        assert len(normal_path_problems) == 1
        assert len(scrubbed_path_problems) == 1

    def test_ignores_non_http_operations(self) -> None:
        span_duration = 2000
        spans = [
            create_span("db", span_duration, "DELETE /api/endpoint2", "hash2"),
            create_span("db", span_duration, "DELETE /api/endpoint1", "hash1"),
            create_span("db", span_duration, "DELETE /api/endpoint3", "hash3"),
        ]
        spans = [modify_span_start(span, span_duration * spans.index(span)) for span in spans]
        problems = self.find_problems(create_event(spans))
        assert len(problems) == 0

    def test_ignores_http_spans_with_gen_ai_parent(self) -> None:
        """Test that HTTP spans with gen_ai.* parent spans are ignored."""
        span_duration = 2000

        # Create a gen_ai.chat span first
        gen_ai_span = create_span("gen_ai.chat", 1000, "AI Chat", "gen_ai_hash")
        gen_ai_span_id = gen_ai_span["span_id"]

        # Create HTTP spans that are children of the gen_ai span
        http_spans = [
            create_span("http.client", span_duration, "GET /api/endpoint1", "hash1"),
            create_span("http.client", span_duration, "GET /api/endpoint2", "hash2"),
            create_span("http.client", span_duration, "GET /api/endpoint3", "hash3"),
        ]

        # Set the parent_span_id to the gen_ai span
        for span in http_spans:
            span["parent_span_id"] = gen_ai_span_id

        # Ensure spans don't overlap
        all_spans = [gen_ai_span] + http_spans
        all_spans = [
            modify_span_start(span, span_duration * all_spans.index(span)) for span in all_spans
        ]

        problems = self.find_problems(create_event(all_spans))
        assert len(problems) == 0
