"""The session regression detector over prebuilt nights: no Snuba, no Kafka (the issue
platform producer is patched)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from sentry.incidents.grouptype import MetricIssue
from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.issues.status_change_message import StatusChangeMessage
from sentry.models.group import GroupStatus
from sentry.sessions_v2.detector import (
    SessionRegressionPacket,
    anomaly_issues,
    ensure_detector,
    issue_fingerprint,
)
from sentry.sessions_v2.grouptype import SessionHealthRegressionGroupType
from sentry.sessions_v2.regressions import ProjectEvaluation, Regression, StoredFinding
from sentry.testutils.cases import TestCase
from sentry.workflow_engine.models import DataPacket, DetectorGroup, DetectorState
from sentry.workflow_engine.processors.detector import process_detectors

NIGHT = datetime(2024, 12, 21, 3, 0, tzinfo=UTC)
PRODUCE = (
    "sentry.workflow_engine.handlers.detector_outcome.issue_platform.produce_occurrence_to_kafka"
)

SPLIT = [
    {"key": "flags.new_checkout", "value": "true"},
    {"key": "browser.name", "value": "Safari"},
]


def errored(delta: float = 0.29, split: list[dict[str, str]] | None = None) -> StoredFinding:
    return {
        "kind": "marker",
        "marker": "Errored",
        "markerId": "errored",
        "metric": "marker_rate(`session.status:errored`)",
        "baseline": 0.03,
        "current": round(0.03 + delta, 4),
        "delta": delta,
        "zScore": 9.0,
        "split": split if split is not None else SPLIT,  # type: ignore[typeddict-item]
        "sessions": 100,
    }


def night(
    days: int,
    regressions: Iterable[Regression] = (),
    holding: Iterable[str] = (),
) -> ProjectEvaluation:
    found = {r.key: r for r in regressions}
    return ProjectEvaluation(
        window_end=NIGHT + timedelta(days=days),
        regressions=found,
        holding=frozenset([*found, *holding]),
    )


class SessionRegressionDetectorTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.detector = ensure_detector(self.project, SessionHealthRegressionGroupType)
        patcher = patch(PRODUCE)
        self.produce: MagicMock = patcher.start()
        self.addCleanup(patcher.stop)

    def run_night(self, evaluation: ProjectEvaluation, **packet: Any) -> dict[Any, Any]:
        data_packet = DataPacket(
            source_id=str(self.project.id),
            packet=SessionRegressionPacket(evaluation=evaluation, **packet),
        )
        results: dict[Any, Any] = {}
        for _, detector_results in process_detectors(data_packet, [self.detector]):
            results.update(detector_results)
        return results

    def sent(self) -> list[IssueOccurrence | StatusChangeMessage]:
        out = []
        for call in self.produce.call_args_list:
            out.append(call.kwargs["occurrence"] or call.kwargs["status_change"])
        self.produce.reset_mock()
        return out

    def test_provisioned_once(self) -> None:
        assert ensure_detector(self.project, SessionHealthRegressionGroupType) == self.detector
        assert self.detector.type == "session_health_regression"
        assert self.detector.detector_handler is not None

    def test_one_issue_per_finding_updated_then_resolved(self) -> None:
        # Night 1: the rollout regresses in its release.
        self.run_night(night(0, [Regression("web-shop@2.4.0", errored())]))
        (opened,) = self.sent()
        assert isinstance(opened, IssueOccurrence)
        assert opened.type is SessionHealthRegressionGroupType
        assert opened.issue_title == "Session health regression: Errored"
        assert "+29.0 pts in web-shop@2.4.0" in opened.subtitle
        assert "flags.new_checkout=true × browser.name=Safari" in opened.subtitle
        fingerprint = opened.fingerprint
        assert issue_fingerprint(self.project.id, "marker:errored") in fingerprint
        state = DetectorState.objects.get(
            detector=self.detector, detector_group_key="marker:errored"
        )
        assert state.is_triggered

        # Night 2: still regressed, now project-wide and in another cohort: the same issue gets
        # tonight's numbers, no new one.
        self.run_night(night(1, [Regression(None, errored(0.2, SPLIT[1:]))]))
        (ongoing,) = self.sent()
        assert isinstance(ongoing, IssueOccurrence)
        assert ongoing.fingerprint == fingerprint
        assert "+20.0 pts:" in ongoing.subtitle

        # Night 3: below the case thresholds but still worse than the baseline: left open.
        assert self.run_night(night(2, holding=["marker:errored"])) == {}
        assert self.sent() == []

        # Night 4: recovered: resolved.
        self.run_night(night(3))
        (resolved,) = self.sent()
        assert isinstance(resolved, StatusChangeMessage)
        assert resolved.fingerprint == fingerprint
        assert resolved.new_status == GroupStatus.RESOLVED
        assert not DetectorState.objects.get(id=state.id).is_triggered

        # Night 5: nothing open, nothing to say.
        assert self.run_night(night(4)) == {}
        assert self.sent() == []

    def test_rerun_of_a_night_is_skipped(self) -> None:
        evaluation = night(0, [Regression(None, errored())])
        self.run_night(evaluation)
        assert len(self.sent()) == 1

        assert self.run_night(evaluation) == {}
        assert self.sent() == []

    def test_findings_are_independent(self) -> None:
        volume: StoredFinding = {
            **errored(400, []),
            "kind": "volume",
            "marker": None,
            "markerId": "volume",
            "metric": "count_unique(session.id)",
        }
        self.run_night(night(0, [Regression(None, errored()), Regression(None, volume)]))
        assert len(self.sent()) == 2

        # Volume recovers, errored holds.
        self.run_night(night(1, [Regression(None, errored())]))
        sent = self.sent()
        assert sorted(type(m).__name__ for m in sent) == ["IssueOccurrence", "StatusChangeMessage"]
        (resolved,) = [m for m in sent if isinstance(m, StatusChangeMessage)]
        assert issue_fingerprint(self.project.id, "volume:volume") in resolved.fingerprint

    def test_flags_and_anomaly_alerts_on_the_occurrence(self) -> None:
        self.run_night(
            night(0, [Regression("web-shop@2.4.0", errored())]),
            anomaly_issues=[("WEB-SHOP-1", "Errors above the forecast")],
        )
        call = self.produce.call_args
        occurrence = call.kwargs["occurrence"]
        event_data = call.kwargs["event_data"]
        assert event_data["release"] == "web-shop@2.4.0"
        assert event_data["tags"] == {"flags.new_checkout": "true", "browser.name": "Safari"}
        # The cohort's flags as event flags, so the issue page's suspect flags apply.
        assert event_data["contexts"]["flags"]["values"] == [
            {"flag": "new_checkout", "result": True}
        ]
        assert occurrence.evidence_data["anomaly_issues"] == ["WEB-SHOP-1"]
        assert any(
            e.name == "Anomaly alerts" and "WEB-SHOP-1" in e.value
            for e in occurrence.evidence_display
        )

    def test_anomaly_issues_are_dynamic_metric_detectors_only(self) -> None:
        dynamic = self.create_detector(
            project=self.project, type=MetricIssue.slug, config={"detection_type": "dynamic"}
        )
        static = self.create_detector(
            project=self.project, type=MetricIssue.slug, config={"detection_type": "static"}
        )
        recent = {"first_seen": NIGHT - timedelta(days=2), "last_seen": NIGHT - timedelta(hours=2)}
        anomaly = self.create_group(project=self.project, **recent)
        threshold = self.create_group(project=self.project, **recent)
        old = self.create_group(
            project=self.project,
            first_seen=NIGHT - timedelta(days=5),
            last_seen=NIGHT - timedelta(days=3),
        )
        DetectorGroup.objects.create(detector=dynamic, group=anomaly)
        DetectorGroup.objects.create(detector=dynamic, group=old)
        DetectorGroup.objects.create(detector=static, group=threshold)

        assert anomaly_issues(self.project, NIGHT - timedelta(days=1), NIGHT) == [
            (anomaly.qualified_short_id, anomaly.title)
        ]
