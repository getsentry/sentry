from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from sentry.issue_detection.detectors.uncompressed_asset_detector import (
    UncompressedAssetSpanDetector,
)
from sentry.issue_detection.performance_detection import (
    get_detection_settings,
    run_detector_on_data,
)
from sentry.issue_detection.performance_problem import PerformanceProblem
from sentry.issues.grouptype import PerformanceUncompressedAssetsGroupType
from sentry.issues.issue_occurrence import IssueEvidence
from sentry.models.options.project_option import ProjectOption
from sentry.spans.grouping.strategy.base import Span
from sentry.testutils.cases import TestCase
from sentry.testutils.issue_detection.event_generators import PROJECT_ID, create_span, get_event


def create_asset_span(
    op: str = "resource.script",
    desc: str = "https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.js",
    duration: float = 1000.0,
    data: dict[str, Any] | None = None,
) -> Span:
    return create_span("resource.script", desc=desc, duration=duration, data=data)


def create_compressed_asset_span() -> Span:
    return create_asset_span(
        desc="https://someothersite.example.com/app.js",
        duration=1.0,
        data={
            "http.response_transfer_size": 5,
            "http.response_content_length": 4,
            "http.decoded_response_content_length": 5,
        },
    )


@pytest.mark.django_db
class UncompressedAssetsDetectorTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._settings = get_detection_settings()

    def find_problems(self, event: dict[str, Any]) -> list[PerformanceProblem]:
        detector = UncompressedAssetSpanDetector(
            self._settings[UncompressedAssetSpanDetector.settings_key], event
        )
        run_detector_on_data(detector, event)
        return list(detector.stored_problems.values())

    def test_detects_uncompressed_asset_with_none_tag(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [None, ["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-6893fb5a8a875d692da96590f40dc6bddd6fcabc",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.js",
                type=PerformanceUncompressedAssetsGroupType,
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

    def test_detects_uncompressed_asset(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-6893fb5a8a875d692da96590f40dc6bddd6fcabc",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.js",
                type=PerformanceUncompressedAssetsGroupType,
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

    def test_detects_uncompressed_asset_with_trailing_query_params(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                    desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.js?query_string=content",
                ),
                create_compressed_asset_span(),
            ],
        }

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-6893fb5a8a875d692da96590f40dc6bddd6fcabc",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.js?query_string=content",
                type=PerformanceUncompressedAssetsGroupType,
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

    def test_detects_uncompressed_asset_stylesheet(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    op="resource.link",
                    desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.css",
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-7f5aaccd4a1347f512fc3d04068b9621baff2783",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.css",
                type=PerformanceUncompressedAssetsGroupType,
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

    def test_does_not_detect_jpg_asset(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    op="resource.link",
                    desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.css",
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-7f5aaccd4a1347f512fc3d04068b9621baff2783",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.css",
                type=PerformanceUncompressedAssetsGroupType,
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

        event["spans"] = [
            create_asset_span(
                op="resource.css",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/some.jpg",
                duration=1000.0,
                data={
                    "http.response_transfer_size": 1_000_000,
                    "http.response_content_length": 1_000_000,
                    "http.decoded_response_content_length": 1_000_000,
                },
            ),
            create_compressed_asset_span(),
        ]

        assert self.find_problems(event) == []

    def test_does_not_detect_woff_asset(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    op="resource.link",
                    desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.css",
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-7f5aaccd4a1347f512fc3d04068b9621baff2783",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.css",
                type=PerformanceUncompressedAssetsGroupType,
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

        event["spans"] = [
            create_asset_span(
                op="resource.css",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.woff2",
                duration=1000.0,
                data={
                    "http.response_transfer_size": 1_000_000,
                    "http.response_content_length": 1_000_000,
                    "http.decoded_response_content_length": 1_000_000,
                },
            ),
            create_compressed_asset_span(),
        ]

        assert self.find_problems(event) == []

    def test_does_not_detect_mobile_uncompressed_asset(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "firefox_mobile"]],
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert len(self.find_problems(event)) == 0

    def test_ignores_assets_under_size(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 99_999,
                        "http.decoded_response_content_length": 99_999,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert len(self.find_problems(event)) == 0

    def test_ignores_compressed_assets(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 101_000,
                        "http.decoded_response_content_length": 100_999,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert len(self.find_problems(event)) == 0

    def test_ignores_assets_under_duration(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "spans": [
                create_asset_span(
                    duration=50.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 101_000,
                        "http.decoded_response_content_length": 101_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert len(self.find_problems(event)) == 0

    def test_detects_problems_from_event(self) -> None:
        event = get_event("uncompressed-assets/uncompressed-script-asset")

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-385f4476d848360e4cb90cbe31457f6bba5bd6a9",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/chunks/app_components_charts_utils_tsx-app_utils_performance_quickTrace_utils_tsx-app_utils_withPage-3926ec.bc434924850c44d4057f.js",
                type=PerformanceUncompressedAssetsGroupType,
                parent_span_ids=[],
                cause_span_ids=[],
                offender_span_ids=["c77b6753eb2fec63"],
                evidence_data={
                    "op": "resource.script",
                    "parent_span_ids": [],
                    "cause_span_ids": [],
                    "offender_span_ids": ["c77b6753eb2fec63"],
                },
                evidence_display=[
                    IssueEvidence(
                        name="Offending Spans",
                        value="resource.script - https://s1.sentry-cdn.com/_static/dist/sentry/chunks/app_components_charts_utils_tsx-app_utils_performance_quickTrace_utils_tsx-app_utils_withPage-3926ec.bc434924850c44d4057f.js",
                        important=True,
                    ),
                ],
            ),
        ]

    def test_respects_project_option(self) -> None:
        project = self.create_project()
        event = get_event("uncompressed-assets/uncompressed-script-asset")
        event["project_id"] = project.id

        settings = get_detection_settings(project)
        detector = UncompressedAssetSpanDetector(
            settings[UncompressedAssetSpanDetector.settings_key], event
        )

        assert detector.is_creation_allowed()

        ProjectOption.objects.set_value(
            project=project,
            key="sentry:performance_issue_settings",
            value={"uncompressed_assets_detection_enabled": False},
        )

        settings = get_detection_settings(project)
        detector = UncompressedAssetSpanDetector(
            settings[UncompressedAssetSpanDetector.settings_key], event
        )

        assert not detector.is_creation_allowed()

    def test_handles_valid_string_values(self) -> None:
        event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        # These should really be ints
                        "http.response_transfer_size": "1_000_000",
                        "http.response_content_length": "1_000_000",
                        "http.decoded_response_content_length": "1_000_000",
                    },
                ),
                create_compressed_asset_span(),
            ],
        }

        assert self.find_problems(event) == [
            PerformanceProblem(
                fingerprint="1-1012-6893fb5a8a875d692da96590f40dc6bddd6fcabc",
                op="resource.script",
                desc="https://s1.sentry-cdn.com/_static/dist/sentry/entrypoints/app.js",
                type=PerformanceUncompressedAssetsGroupType,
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
        valid_data = {
            "http.response_transfer_size": 1_000_000,
            "http.response_content_length": 1_000_000,
            "http.decoded_response_content_length": 1_000_000,
        }
        event: dict[str, Any] = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(duration=1000.0, data=valid_data),
                create_compressed_asset_span(),
            ],
        }

        span = event["spans"][0]
        span["project_id"] = self.project.id
        span["organization_id"] = self.project.organization.id

        for invalid_value, expected_description in [
            (12.31, "non_integer_float"),
            ("NaN", "non_number_float"),
            ("[Filtered]", "non_number_string"),
            ("dogs are great", "non_number_string"),
        ]:
            for key in [
                "http.response_transfer_size",
                "http.response_content_length",
                "http.decoded_response_content_length",
            ]:
                # Only check one invalid value per loop iteration
                span["data"] = {**valid_data, key: invalid_value}

                assert self.find_problems(event) == []  # No problem found, but also no crash

                mock_logger_warning.assert_called_with(
                    "issue_detectors.invalid_data",
                    extra={
                        "detector": "uncompressed_asset",
                        "span_id": span["span_id"],
                        "trace_id": span["trace_id"],
                        "project_id": span["project_id"],
                        "org_id": span["organization_id"],
                        "key": key,
                        "value": invalid_value,
                        "error": (
                            f"ValueError(\"Couldn't convert <{expected_description}> to <int>. "
                            + f'Invalid value: {invalid_value}")'
                        ),
                    },
                )

    def test_works_with_old_and_new_attribute_names(self) -> None:
        old_names_event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response_transfer_size": 1_000_000,
                        "http.response_content_length": 1_000_000,
                        "http.decoded_response_content_length": 1_000_000,
                    },
                ),
                create_compressed_asset_span(),
            ],
        }
        new_names_event = {
            "event_id": "a" * 16,
            "project": PROJECT_ID,
            "tags": [["browser.name", "chrome"]],
            "spans": [
                create_asset_span(
                    duration=1000.0,
                    data={
                        "http.response.size": 1_000_000,
                        "http.response.body.size": 1_000_000,
                        "http.response.body.decoded_size": 1_000_000,
                    },
                ),
                create_asset_span(
                    desc="https://dogs_are_great.com/adopt_dont_shop.js",
                    duration=1.0,
                    data={
                        "http.response.size": 5,
                        "http.response.body.size": 4,
                        "http.response.body.decoded_size": 5,
                    },
                ),
            ],
        }

        old_names_problems = self.find_problems(old_names_event)
        new_names_problems = self.find_problems(new_names_event)
        assert len(old_names_problems) == len(new_names_problems) == 1
        assert old_names_problems == new_names_problems
