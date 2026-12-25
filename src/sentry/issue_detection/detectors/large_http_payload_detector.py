from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from sentry.issues.grouptype import PerformanceLargeHTTPPayloadGroupType
from sentry.issues.issue_occurrence import IssueEvidence

from ..base import DetectorType, PerformanceDetector
from ..detectors.utils import (
    RESPONSE_BODY_SIZE_KEYS,
    fingerprint_http_spans,
    get_notification_attachment_body,
    get_numeric_value_from_span,
    get_span_description,
    get_span_duration,
    get_span_evidence_value,
    get_url_from_span,
    safer_urlparse,
)
from ..performance_problem import PerformanceProblem
from ..types import Span

# Matches a file extension, ignoring query parameters at the end
EXTENSION_REGEX = re.compile(r"\.([a-zA-Z0-9]+)/?(?!/)(\?.*)?$")
EXTENSION_ALLOW_LIST = ("JSON",)


class LargeHTTPPayloadDetector(PerformanceDetector):
    type = DetectorType.LARGE_HTTP_PAYLOAD
    settings_key = DetectorType.LARGE_HTTP_PAYLOAD

    def __init__(
        self,
        settings: dict[str, Any],
        event: dict[str, Any],
        detector_id: int | None = None,
    ) -> None:
        super().__init__(settings, event, detector_id)

        self.consecutive_http_spans: list[Span] = []
        self.filtered_paths = [
            path.strip() if path.strip().endswith("/") else path.strip() + "/"
            for path in self.settings.get("filtered_paths", "").split(",")
            if path.strip()
        ]

    def visit_span(self, span: Span) -> None:
        if not self._is_span_eligible(span):
            return

        encoded_body_size = get_numeric_value_from_span(
            span,
            keys=RESPONSE_BODY_SIZE_KEYS,
            detector="large_http_payload",
            number_type=int,
        )
        if not encoded_body_size:
            return

        payload_size_threshold = self.settings["payload_size_threshold"]

        if encoded_body_size > payload_size_threshold:
            self._store_performance_problem(span)

    def _store_performance_problem(self, span: Span) -> None:
        fingerprint = self._fingerprint(span)
        offender_span_id: str = span["span_id"]
        desc = get_span_description(span)

        evidence_data = {
            "parent_span_ids": [],
            "cause_span_ids": [],
            "offender_span_ids": [offender_span_id],
            "op": "http",
            "transaction_name": self._event.get("transaction", ""),
            "repeating_spans": get_span_evidence_value(span),
            "repeating_spans_compact": get_span_evidence_value(span, include_op=False),
            "num_repeating_spans": 1,
        }
        if self.detector_id is not None:
            evidence_data["detector_id"] = self.detector_id

        self.stored_problems[fingerprint] = PerformanceProblem(
            fingerprint=fingerprint,
            op="http",
            desc=desc,
            type=PerformanceLargeHTTPPayloadGroupType,
            cause_span_ids=[],
            parent_span_ids=[],
            offender_span_ids=[offender_span_id],
            evidence_display=[
                IssueEvidence(
                    name="Offending Spans",
                    value=get_notification_attachment_body(
                        "http",
                        desc,
                    ),
                    # Has to be marked important to be displayed in the notifications
                    important=True,
                )
            ],
            evidence_data=evidence_data,
        )

    def _is_span_eligible(self, span: Span) -> bool:
        span_id = span.get("span_id", None)
        op: str = span.get("op", "") or ""
        hash = span.get("hash", None)
        description = get_span_description(span)

        if not span_id or not op or not hash or not description:
            return False

        # This detector is only available for HTTP spans
        if not op.startswith("http"):
            return False

        if get_span_duration(span) < timedelta(milliseconds=self.settings["minimum_span_duration"]):
            return False

        span_data = span.get("data") or {}
        url_path_data = span_data.get("url.path")
        url = get_url_from_span(span) or (
            url_path_data if isinstance(url_path_data, str) and url_path_data else description
        )
        try:
            url_path = safer_urlparse(url).path
        except ValueError:
            url_path = url.split("?", 1)[0].split("#", 1)[0]
        extension = EXTENSION_REGEX.search(url_path.upper())
        if extension and extension.group(1) not in EXTENSION_ALLOW_LIST:
            return False

        if any(x in url_path for x in ["_next/static/", "_next/data/"]):
            return False

        if span_data.get("http.request.prefetch"):
            return False

        if self.filtered_paths:
            try:
                # Give the final segment the same trailing slash as the configured paths.
                url_path = safer_urlparse(url).path.rstrip("/") + "/"
            except ValueError:
                # We can't fingerprint a malformed URL either.
                return False

            if any(path in url_path for path in self.filtered_paths):
                return False

        return True

    def _fingerprint(self, span: Span) -> str:
        hashed_url_paths = fingerprint_http_spans([span])
        return f"1-{PerformanceLargeHTTPPayloadGroupType.type_id}-{hashed_url_paths}"

    def is_creation_allowed(self) -> bool:
        return self.settings["detection_enabled"]
