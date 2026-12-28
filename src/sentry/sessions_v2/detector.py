"""The session regression detector: a workflow-engine detector per project that turns the
nightly session cohort regressions (`sentry.sessions_v2.regressions`) into issues.

Each `finding_key` (a marker, a classifier, or the session volume) is a detector group key, so a
project has at most one open issue per key:

- a regression opens the issue, with the release and cohort that explain it tonight;
- a regression that holds the next night adds an occurrence to the same issue, so it shows the
  latest numbers and cohort;
- a key that recovers resolves its issue. A change still past the finding thresholds in the worse
  direction (but no longer past the case thresholds) leaves the issue open as it is, so an issue
  doesn't flap open and closed around the case threshold.

Issues reach the inbox and automations like every other detector's: the workflow engine's
issue stream picks them up. The occurrence carries the cohort's `flags.*` terms as the event's
feature flags, so the issue page's suspect flags apply, and names the project's open anomaly
alert issues from the same window, so the two are read together.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, override

from django.db import router, transaction

from sentry.issues.grouptype import GroupType
from sentry.issues.issue_occurrence import IssueEvidence
from sentry.locks import locks
from sentry.models.group import Group, GroupStatus
from sentry.models.project import Project
from sentry.utils import metrics
from sentry.workflow_engine.handlers.detector.base import (
    DetectorEvaluations,
    DetectorGroupValues,
    DetectorOccurrence,
    EventData,
)
from sentry.workflow_engine.handlers.detector.stateful import StatefulDetectorHandler
from sentry.workflow_engine.models import (
    DataConditionGroup,
    DataPacket,
    Detector,
    DetectorGroup,
    DetectorState,
)
from sentry.workflow_engine.models.data_condition import Condition, DataCondition
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.types import DetectorGroupKey, DetectorPriorityLevel

if TYPE_CHECKING:
    from sentry.sessions_v2.regressions import ProjectEvaluation, Regression

logger = logging.getLogger(__name__)

REGRESSED = 1
RECOVERED = 0
PRIORITY = DetectorPriorityLevel.MEDIUM


@dataclass(frozen=True)
class SessionRegressionPacket:
    """One night of a project, for its session regression detector."""

    evaluation: ProjectEvaluation
    # The project's open anomaly alert issues (metric issues of dynamic detectors) seen in the
    # window, as (short id, title).
    anomaly_issues: Sequence[tuple[str, str]] = ()


def issue_fingerprint(project_id: int, key: str) -> str:
    """One issue per project and finding key, whichever release or cohort drives it."""
    return f"session-health-regression:{project_id}:{key}"


def _split_text(regression: Regression) -> str:
    return " × ".join(f"{t['key']}={t['value']}" for t in regression.finding["split"])


def describe(regression: Regression) -> str:
    finding = regression.finding
    where = f" in {regression.release}" if regression.release else ""
    if finding["kind"] == "volume":
        text = (
            f"Sessions {finding['current']:.0f} vs {finding['baseline']:.0f} a day"
            f" over the previous week{where}"
        )
    else:
        points = finding["delta"] * 100
        text = (
            f"{finding['marker']} {points:+.1f} pts{where}: "
            f"{finding['current']:.1%} vs {finding['baseline']:.1%} over the previous week"
        )
    if finding["split"]:
        text += ", driven by " + _split_text(regression)
    return text


class SessionRegressionDetectorHandler(StatefulDetectorHandler[SessionRegressionPacket, int]):
    @property
    def group_type(self) -> type[GroupType]:
        from sentry.issues.grouptype import registry

        group_type = registry.get_by_slug(self.detector.type)
        assert group_type is not None, f"No GroupType registered for {self.detector.type}"
        return group_type

    @override
    def extract_dedupe_value(self, data_packet: DataPacket[SessionRegressionPacket]) -> int:
        # Nights are processed in order; a rerun of the same night is skipped.
        return int(data_packet.packet.evaluation.window_end.timestamp())

    @override
    def extract_value(
        self, data_packet: DataPacket[SessionRegressionPacket]
    ) -> DetectorGroupValues[int]:
        """REGRESSED for every key past the case thresholds tonight, RECOVERED for every key with
        an open issue that is no longer worse than its baseline. An open key still worse, but
        below the case thresholds, is left out: not recovered yet."""
        evaluation = data_packet.packet.evaluation
        values: DetectorGroupValues[int] = DetectorGroupValues(
            {key: REGRESSED for key in evaluation.regressions}
        )
        for key in self._open_keys():
            if key not in values and key not in evaluation.holding:
                values[key] = RECOVERED
        return values

    def _open_keys(self) -> list[str]:
        return [
            key
            for key in DetectorState.objects.filter(
                detector=self.detector, is_triggered=True
            ).values_list("detector_group_key", flat=True)
            if key
        ]

    @override
    def build_issue_fingerprint(self, group_key: DetectorGroupKey = None) -> list[str]:
        assert group_key is not None
        return [issue_fingerprint(self.detector.project_id, group_key)]

    @override
    def evaluate(
        self,
        data_packet: DataPacket[SessionRegressionPacket],
        values: Mapping[DetectorGroupKey, int],
    ) -> DetectorEvaluations:
        """The stateful evaluation opens and resolves issues on transitions. A regression that
        holds is no transition, so it is added here: one more occurrence for the open issue,
        with tonight's numbers."""
        dedupe_value = self.extract_dedupe_value(data_packet)
        before = self.state_manager.get_state_data(list(values))
        evaluations = super().evaluate(data_packet, values)
        results = dict(evaluations.evaluations)
        for key, value in values.items():
            state = before[key]
            if (
                value != REGRESSED
                or key in results
                or not state.is_triggered
                or dedupe_value <= state.dedupe_value
            ):
                continue
            trigger, _ = self.evaluate_conditions(value)
            results[key] = self._build_detector_evaluation_result(
                key, state.status, trigger, data_packet, value, state.activation_id
            )
            metrics.incr("sessions_v2.regressions.ongoing")
        return DetectorEvaluations(evaluations=results, tainted=evaluations.tainted)

    @override
    def create_occurrence(
        self,
        evaluation: DetectorEvaluation,
        data_packet: DataPacket[SessionRegressionPacket],
    ) -> tuple[DetectorOccurrence, EventData]:
        key = evaluation.data["group_key"]
        assert key is not None
        packet = data_packet.packet
        regression = packet.evaluation.regressions[key]
        finding = regression.finding
        description = describe(regression)
        split = _split_text(regression)
        project = self.detector.project
        assert project is not None
        anomalies = ", ".join(f"{short_id} ({title})" for short_id, title in packet.anomaly_issues)

        occurrence = DetectorOccurrence(
            issue_title=f"Session health regression: {finding['marker'] or 'Session volume'}",
            subtitle=description,
            evidence_data={
                "kind": finding["kind"],
                "marker": finding["marker"],
                "marker_id": finding.get("markerId"),
                "metric": finding["metric"],
                "baseline": finding["baseline"],
                "current": finding["current"],
                "delta": finding["delta"],
                "z_score": finding["zScore"],
                "split": finding["split"],
                "release": regression.release,
                "window_end": packet.evaluation.window_end.isoformat(),
                "anomaly_issues": [short_id for short_id, _ in packet.anomaly_issues],
            },
            evidence_display=[
                IssueEvidence(name="Regression", value=description, important=True),
                IssueEvidence(name="Metric", value=finding["metric"], important=False),
                *([IssueEvidence(name="Driven by", value=split, important=False)] if split else []),
                *(
                    [IssueEvidence(name="Anomaly alerts", value=anomalies, important=False)]
                    if anomalies
                    else []
                ),
            ],
            type=self.group_type,
            level="warning",
            culprit=regression.release or project.slug,
            priority=evaluation.priority,
            detection_time=packet.evaluation.window_end,
        )
        terms = finding["split"]
        event_data: EventData = {
            "platform": project.platform or "other",
            "tags": {term["key"]: term["value"] for term in terms},
            # The cohort's flags as the event's flags, for the issue page's suspect flags.
            "contexts": {
                "flags": {
                    "values": [
                        {"flag": t["key"].removeprefix("flags."), "result": _flag_value(t["value"])}
                        for t in terms
                        if t["key"].startswith("flags.")
                    ]
                }
            },
        }
        if regression.release:
            event_data["release"] = regression.release
        return occurrence, event_data


def _flag_value(value: str) -> bool | str:
    return {"true": True, "false": False}.get(value.lower(), value)


def ensure_detector(project: Project, group_type: type[GroupType]) -> Detector:
    """The project's session regression detector, created on first use: a REGRESSED condition
    at medium priority and a RECOVERED one that resolves."""
    try:
        return Detector.get_default_detector_for_project(project.id, group_type.slug)
    except Detector.DoesNotExist:
        pass

    lock = locks.get(
        f"session-regression-detector:{project.id}", duration=5, name="session_regression_detector"
    )
    with (
        lock.blocking_acquire(initial_delay=0.1, timeout=5),
        transaction.atomic(router.db_for_write(Detector)),
    ):
        existing = Detector.objects.filter(type=group_type.slug, project=project).first()  # noqa: S035
        if existing:
            return existing
        condition_group = DataConditionGroup.objects.create(
            logic_type=DataConditionGroup.Type.ANY, organization_id=project.organization_id
        )
        DataCondition.objects.create(
            comparison=REGRESSED,
            type=Condition.EQUAL,
            condition_result=PRIORITY,
            condition_group=condition_group,
        )
        DataCondition.objects.create(
            comparison=RECOVERED,
            type=Condition.EQUAL,
            condition_result=DetectorPriorityLevel.OK,
            condition_group=condition_group,
        )
        return Detector.objects.create(
            type=group_type.slug,
            project=project,
            name="Session health regressions",
            config={},
            workflow_condition_group=condition_group,
        )


def anomaly_issues(project: Project, start: datetime, end: datetime) -> list[tuple[str, str]]:
    """The project's unresolved anomaly alert issues seen in the window: metric issues of
    metric detectors using dynamic (anomaly) detection."""
    from sentry.incidents.grouptype import MetricIssue

    detector_ids = list(
        Detector.objects.filter(
            project_id=project.id, type=MetricIssue.slug, config__detection_type="dynamic"
        ).values_list("id", flat=True)
    )
    if not detector_ids:
        return []
    group_ids = DetectorGroup.objects.filter(detector_id__in=detector_ids).values_list(
        "group_id", flat=True
    )
    groups = Group.objects.filter(
        id__in=group_ids,
        project_id=project.id,
        status=GroupStatus.UNRESOLVED,
        last_seen__gte=start,
        first_seen__lt=end,
    ).order_by("-last_seen")[:5]
    return [(group.qualified_short_id or str(group.id), group.title) for group in groups]


def run_session_regression_detector(
    project: Project,
    window_end: datetime,
    thresholds: Any = None,
) -> tuple[ProjectEvaluation, dict[DetectorGroupKey, DetectorEvaluation]]:
    """Evaluate the project's night ending at `window_end` and run it through its detector:
    opens, updates and resolves its issues. Returns the night's evaluation and the detector's
    results by finding key."""
    from sentry.sessions_v2.grouptype import SessionHealthRegressionGroupType
    from sentry.sessions_v2.regressions import DEFAULT_THRESHOLDS, WINDOW, evaluate_project
    from sentry.workflow_engine.processors.detector import process_detectors

    evaluation = evaluate_project(project, window_end, thresholds or DEFAULT_THRESHOLDS)
    detector = ensure_detector(project, SessionHealthRegressionGroupType)
    packet = DataPacket(
        source_id=str(project.id),
        packet=SessionRegressionPacket(
            evaluation=evaluation,
            anomaly_issues=anomaly_issues(project, window_end - WINDOW, window_end),
        ),
    )
    results: dict[DetectorGroupKey, DetectorEvaluation] = {}
    for _, detector_results in process_detectors(packet, [detector]):
        results.update(detector_results)
    metrics.incr("sessions_v2.regressions.evaluated", amount=len(results))
    return evaluation, results
