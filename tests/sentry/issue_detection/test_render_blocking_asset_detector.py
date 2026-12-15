from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from sentry.issue_detection.detectors.render_blocking_asset_span_detector import (
    RenderBlockingAssetSpanDetector,
)
from sentry.issue_detection.performance_detection import (
    get_detection_settings,
    run_detector_on_data,
)
from sentry.issue_detection.performance_problem import PerformanceProblem
from sentry.issues.grouptype import PerformanceRenderBlockingAssetSpanGroupType
from sentry.models.options.project_option import ProjectOption
from sentry.testutils.cases import TestCase
from sentry.testutils.issue_detection.event_generators import (
    PROJECT_ID,
    create_span,
    modify_span_start,
)


def _valid_render_blocking_asset_event(url: str) -> dict[str, Any]:
    return {
        "event_id": "a" * 16,
        "project": PROJECT_ID,
        "measurements": {
            "fcp": {
                "value": 2500.0,
                "unit": "millisecond",
            }
        },
        "spans": [
            create_span(
                "resource.script",
                desc=url,
                duration=1000.0,
                data={
                    "http.response_transfer_size": 1200000,
                    "http.response_content_length": 1200000,
                    "http.decoded_response_content_length": 2000000,
                    "resource.render_blocking_status": "blocking",
                },
            ),
        ],
        "contexts": {
            "trace": {
                "span_id": "c" * 16,
            }
        },
        "transaction": "/",
    }


def find_problems(settings: dict[str, Any], event: dict[str, Any]) -> list[PerformanceProblem]:
    detector = RenderBlockingAssetSpanDetector(settings, event)
    run_detector_on_data(detector, event)
    return list(detector.stored_problems.values())


@pytest.mark.django_db
class RenderBlockingAssetDetectorTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._settings = get_detection_settings()

    def find_problems(self, event: dict[str, Any]) -> list[PerformanceProblem]:
        return find_problems(self._settings[RenderBlockingAssetSpanDetector.settings_key], event)

    def test_detects_render_blocking_asset(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1004-ba43281143a88ba902029356cb543dd0bff8f41c",
                op="resource.script",
                desc="https://example.com/a.js",
                type=PerformanceRenderBlockingAssetSpanGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["bbbbbbbbbbbbbbbb"],
                evidence_data={
                    "op": "resource.script",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["bbbbbbbbbbbbbbbb"],
                },
                evidence_display=[],
            )
        ]

    def test_respects_project_option(self) -> None:
        project = self.create_project()
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        event["project_id"] = project.id

        settings = get_detection_settings(project)
        detector = RenderBlockingAssetSpanDetector(
            settings[RenderBlockingAssetSpanDetector.settings_key], event
        )

        assert detector.is_creation_allowed()

        ProjectOption.objects.set_value(
            project=project,
            key="sentry:performance_issue_settings",
            value={"large_render_blocking_asset_detection_enabled": False},
        )

        settings = get_detection_settings(project)
        detector = RenderBlockingAssetSpanDetector(
            settings[RenderBlockingAssetSpanDetector.settings_key], event
        )

        assert not detector.is_creation_allowed()

    def test_does_not_detect_if_resource_overlaps_fcp(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")

        for span in event["spans"]:
            if span["op"] == "resource.script":
                modify_span_start(span, 2000.0)

        assert self.find_problems(event) == []

    def test_does_not_detect_with_no_fcp(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        event["measurements"]["fcp"]["value"] = None
        assert self.find_problems(event) == []

    def test_does_not_detect_with_no_measurements(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        event["measurements"] = None
        assert self.find_problems(event) == []

    def test_does_not_detect_with_short_render_blocking_asset(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        for span in event["spans"]:
            if span["op"] == "resource.script":
                span["timestamp"] = 0.1
        assert self.find_problems(event) == []

    def test_does_not_detect_if_too_small(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        for span in event["spans"]:
            if span["op"] == "resource.script":
                span["data"]["http.response_content_length"] = 400000
        assert self.find_problems(event) == []

    def test_does_not_detect_if_missing_size(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        for span in event["spans"]:
            if span["op"] == "resource.script":
                del span["data"]
        assert self.find_problems(event) == []

    def test_does_not_detect_if_too_large(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        for span in event["spans"]:
            if span["op"] == "resource.script":
                # This is a real value we saw in production.
                span["data"]["http.response_content_length"] = 18446744073709552000
        assert self.find_problems(event) == []

    def test_detects_if_render_blocking_status_is_missing(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        for span in event["spans"]:
            del span["data"]["resource.render_blocking_status"]

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1004-ba43281143a88ba902029356cb543dd0bff8f41c",
                op="resource.script",
                desc="https://example.com/a.js",
                type=PerformanceRenderBlockingAssetSpanGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["bbbbbbbbbbbbbbbb"],
                evidence_data={
                    "op": "resource.script",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["bbbbbbbbbbbbbbbb"],
                },
                evidence_display=[],
            )
        ]

    def test_does_not_detect_if_render_blocking_status_is_non_blocking(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        for span in event["spans"]:
            span["data"]["resource.render_blocking_status"] = "non-blocking"

        assert self.find_problems(event) == []

    def test_handles_valid_string_encoded_body_size(self) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        event["spans"][0]["data"]["http.response_content_length"] = "1200000"

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1004-ba43281143a88ba902029356cb543dd0bff8f41c",
                op="resource.script",
                desc="https://example.com/a.js",
                type=PerformanceRenderBlockingAssetSpanGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["bbbbbbbbbbbbbbbb"],
                evidence_data={
                    "op": "resource.script",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["bbbbbbbbbbbbbbbb"],
                },
                evidence_display=[],
            )
        ]

    @patch("sentry.issue_detection.detectors.utils.logger.warning")
    def test_handles_invalid_encoded_body_size_values(self, mock_logger_warning: MagicMock) -> None:
        event = _valid_render_blocking_asset_event("https://example.com/a.js")
        span = event["spans"][0]
        span["project_id"] = self.project.id
        span["organization_id"] = self.project.organization.id

        for invalid_value, expected_description in [
            (12.31, "non_integer_float"),
            ("NaN", "non_number_float"),
            ("[Filtered]", "non_number_string"),
            ("dogs are great", "non_number_string"),
        ]:
            span["data"] = {"http.response_content_length": invalid_value}

            assert self.find_problems(event) == []  # No problem found, but also no crash
            mock_logger_warning.assert_called_with(
                "issue_detectors.invalid_data",
                extra={
                    "detector": "render_blocking_asset",
                    "span_id": span["span_id"],
                    "trace_id": span["trace_id"],
                    "project_id": span["project_id"],
                    "org_id": span["organization_id"],
                    "key": "http.response_content_length",
                    "value": invalid_value,
                    "error": (
                        f"ValueError(\"Couldn't convert <{expected_description}> to <int>. "
                        + f'Invalid value: {invalid_value}")'
                    ),
                },
            )

    def test_works_with_old_and_new_attribute_names(self) -> None:
        old_names_event = _valid_render_blocking_asset_event("https://dogs.are.great/fetch.js")
        new_names_event = _valid_render_blocking_asset_event("https://dogs.are.great/fetch.js")
        new_names_event["spans"][0]["data"] = {
            "http.response.size": 1200000,
            "http.response.body.size": 1200000,
            "http.response.body.decoded_size": 2000000,
            "resource.render_blocking_status": "blocking",
        }

        old_names_problems = self.find_problems(old_names_event)
        new_names_problems = self.find_problems(new_names_event)
        assert len(old_names_problems) == len(new_names_problems) == 1
        assert old_names_problems == new_names_problems


@pytest.mark.django_db
@pytest.mark.parametrize(
    "expected,first_url,second_url",
    [
        # same path
        (True, "/foo.js", "/foo.js"),
        # different path
        (False, "/foo.js", "/bar.js"),
        # different query strings
        (True, "/foo.js?bar", "/foo.js?baz"),
        # same file chunks
        (
            True,
            "/foo.6a7a65d8.chunk.js",
            "/foo.9aa723de.chunk.js",
        ),
        # different file chunks
        (
            False,
            "/foo.6a7a65d8.chunk.js",
            "/bar.9aa723de.chunk.js",
        ),
        # numbered chunks
        (True, "/2.6a7a65d8.chunk.js", "/3.9aa723de.chunk.js"),
        # same file, trailing hashes (dot)
        (True, "/foo.6a7a65d8.js", "/foo.9aa723de.js"),
        # same file, trailing hashes (dash)
        (
            True,
            "/foo-6a7a65d8bf641868d8683022a5b62f54.js",
            "/foo-9aa723de2aa141eeb2e61a2c6bbf0d53.js",
        ),
        # same file, trailing hashes, different extension
        (True, "/foo.6a7a65d8.woff2", "/foo.9aa723de.woff2"),
        # different file, trailing hashes (dot)
        (False, "/foo.6a7a65d8.js", "/bar.9aa723de.js"),
        # different file, trailing hashes (dash)
        (
            False,
            "/foo-6a7a65d8bf641868d8683022a5b62f54.js",
            "/bar-9aa723de2aa141eeb2e61a2c6bbf0d53.js",
        ),
        # same file, trailing double hash
        (
            True,
            "/foo-6dbbbd06.cfdb8c53.js",
            "/foo-7753eadb.362e3029.js",
        ),
        # different file, trailing double hash
        (
            False,
            "/foo-6dbbbd06.cfdb8c53.js",
            "/bar-7753eadb.362e3029.js",
        ),
        # filename is just a hash
        (
            True,
            "/6a7a65d8bf641868d868.js",
            "/9aa723de2aa141eeb2e6.js",
        ),
        # filename is a hash, but too short to avoid false positives
        (
            False,
            "/6a7a65d8.js",
            "/9aa723de.js",
        ),
        # path contains a hash
        (
            True,
            "/6a7a65d8bf641868d868/foo.js",
            "/9aa723de2aa141eeb2e6/foo.js",
        ),
        # path contains a hash, but too short to avoid false positives
        (
            False,
            "/6a7a65d8/foo.js",
            "/9aa723de/foo.js",
        ),
        # filename is a UUID
        (
            True,
            "/6a7a65d8-bf64-1868-d868-3022a5b62f54.js",
            "/9aa723de-2aa1-41ee-b2e6-1a2c6bbf0d53.js",
        ),
        # dot-separated version number, same file
        (
            True,
            "/v7.7.19.1.2/foo.js",
            "/v8.10/foo.js",
        ),
        # dot-separated version number, different file
        (
            False,
            "/v7.7.19.1.2/foo.js",
            "/v8.10/bar.js",
        ),
        # version number without dots, same file
        (
            True,
            "/v1/foo.js",
            "/v20220301115713/foo.js",
        ),
        # version number without dots, different file
        (
            False,
            "/v1/foo.js",
            "/v20220301115713/bar.js",
        ),
        # same path, numeric filename
        (
            True,
            "/foo/1.js",
            "/foo/23.js",
        ),
        # same path, numeric filename, different extension
        (
            False,
            "/foo/1.css",
            "/foo/23.js",
        ),
        # different path, numeric filename
        (
            False,
            "/foo/1.js",
            "/bar/23.js",
        ),
        # same path, partially numeric filename
        (
            False,
            "/foo/bar1.js",
            "/foo/bar2.js",
        ),
    ],
)
def test_fingerprint_similarity(expected: bool, first_url: str, second_url: str) -> None:
    first_event = _valid_render_blocking_asset_event(first_url)
    second_event = _valid_render_blocking_asset_event(second_url)
    settings = get_detection_settings()[RenderBlockingAssetSpanDetector.settings_key]
    first_problems = find_problems(settings, first_event)
    second_problems = find_problems(settings, second_event)
    assert len(first_problems) == 1
    assert len(second_problems) == 1
    if expected:
        assert first_problems[0].fingerprint == second_problems[0].fingerprint
    else:
        assert first_problems[0].fingerprint != second_problems[0].fingerprint
