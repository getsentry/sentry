"""Evaluate one organization minute by minute and publish anomaly decisions.

Each minute, detectors propose episode actions. `Admission` reports only unusual opens and
keeps the rest as routine support, promoting a routine episode later if it escalates
unusually, lasts unusually long, coincides with a failure in its service (harm) or is
vouched for by a nearby new issue. `Correlator` groups episodes into anomalies, and
`DecisionLog` turns anomaly actions into the decisions published to Workflow Engine.
"""

from bisect import bisect_right, insort
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from math import isfinite
from typing import Literal, NotRequired, TypedDict

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    EpisodeAction,
    EpisodeKey,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    Urgency,
    hour_of,
)
from sentry.anomaly_detection.correlation.correlator import (
    AnomalyAction,
    CorrelationState,
    Correlator,
    FootprintSource,
)
from sentry.anomaly_detection.correlation.footprint import ERROR_SIGNALS, service_of
from sentry.anomaly_detection.correlation.shared_dependencies import (
    SharedDependencies,
    learn_shared_dependencies,
)
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.deviations import DeviationTracker, DeviationTrackerState
from sentry.anomaly_detection.evaluation.novelty import Novelty, NoveltyState, size_of
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftSeriesState, RateShiftTracker
from sentry.anomaly_detection.evaluation.series import MinuteSeries, build
from sentry.anomaly_detection.inputs.measurements import SeriesQuery, series_query
from sentry.anomaly_detection.inputs.shapes import SeriesShape

_MINUTE = timedelta(minutes=1)
# A failure in the same service starting this long before a routine dependency change, or
# while it lasts, promotes the change.
_HARM_WINDOW = timedelta(minutes=10)
# A new issue starting within this long of a routine service-wide error change vouches for it.
_VOUCH_WINDOW = timedelta(minutes=30)
# How long a standalone new issue holds its anomaly open.
_POINT_LIFETIME = timedelta(minutes=30)
# Observed minutes before a routine episode's duration is first judged.
_FIRST_DURATION_CHECK_MINUTES = 60.0
# How long known issues and past failures stay available as context.
CONTEXT_HORIZON = timedelta(hours=6)
# A low-urgency anomaly is published only once this many independent changes corroborate it.
_MIN_INDEPENDENT_EVIDENCE = 2
_HARM_PROMOTABLE_SIGNALS = frozenset({Signal.OUTBOUND_DB, Signal.OUTBOUND_HTTP})
_VOUCHABLE_SIGNALS = frozenset({Signal.ERROR_RATE, Signal.FAILED_RATE, Signal.ERRORS})


class AnomalyEvidence(TypedDict):
    """Occurrence evidence. Only project-scoped facts about the root change: its own series,
    never other services, other projects or free-form issue evidence."""

    signal: Signal
    change_type: ChangeType
    started_at: str  # ISO 8601, UTC.
    actual: NotRequired[float]
    expected: NotRequired[float]
    confidence: NotRequired[float]
    # The root series, so an investigation can query exactly what moved.
    metric: Metric
    dimension_value: NotRequired[str]  # The endpoint, database, domain, release or issue.
    series: SeriesQuery


@dataclass(frozen=True)
class AnomalyDecision:
    group_key: AnomalyKey
    project_id: int
    timestamp: Minute
    urgency: Urgency
    is_resolved: bool
    # Not sent to Seer, which reads the signal and the series instead.
    title: str
    evidence: AnomalyEvidence
    env: str  # Empty means no environment.


@dataclass(frozen=True)
class Rejection:
    """A change the evaluator detected and decided not to publish as an anomaly.

    `routine`: its episode was judged not unusual and ended without being promoted.
    `low_evidence`: its anomaly closed with too few independent changes to publish.
    `key` is stable for one rejected change, so replayed minutes store it once.
    """

    key: str
    reason: Literal["routine", "low_evidence"]
    project_id: int
    env: str
    signal: Signal
    metric: Metric
    dim_value: str
    change_type: ChangeType
    started_at: Minute
    ended_at: Minute
    actual: float | None
    expected: float | None
    title: str
    urgency: Urgency | None = None


def _rejection(
    reason: Literal["routine", "low_evidence"],
    episode: Episode,
    ended_at: Minute,
    urgency: Urgency | None = None,
) -> Rejection:
    series_key = episode.series_key
    return Rejection(
        key=f"{series_key}|{episode.change_type}|{episode.start.isoformat()}",
        reason=reason,
        project_id=series_key.project_id,
        env=series_key.env,
        signal=series_key.signal,
        metric=series_key.metric,
        dim_value=series_key.dim_value,
        change_type=episode.change_type,
        started_at=episode.start,
        ended_at=ended_at,
        actual=episode.actual if isfinite(episode.actual) else None,
        expected=episode.expected if isfinite(episode.expected) else None,
        title=_PUBLIC_TITLES.get(series_key.signal, "Unexpected change detected"),
        urgency=urgency,
    )


@dataclass(frozen=True)
class EvaluatorConfig:
    """Optional evaluation stages."""

    rate_shifts: bool = True
    novelty_admission: bool = True
    shared_dependencies: bool = True


@dataclass
class AdmissionState:
    # Routine episodes, kept as possible support until they become unusual.
    routine: dict[EpisodeKey, Episode] = field(default_factory=dict)
    # Observed minutes after which a routine episode's duration is judged again.
    next_duration_check_minutes: dict[EpisodeKey, float] = field(default_factory=dict)
    # Recent failures by service, which make routine dependency changes worth reporting.
    harm: dict[Service, list[Episode]] = field(default_factory=dict)


@dataclass
class EvaluatorState:
    """Everything an organization evaluator carries between runs, besides measurements."""

    next_minute: Minute | None = None
    deviations: DeviationTrackerState = field(default_factory=DeviationTrackerState)
    rate_shifts: dict[SeriesKey, RateShiftSeriesState] = field(default_factory=dict)
    novelty: NoveltyState = field(default_factory=NoveltyState)
    correlation: CorrelationState = field(default_factory=CorrelationState)
    admission: AdmissionState = field(default_factory=AdmissionState)
    # The last decision published for each anomaly, i.e. what Workflow Engine was told.
    published: dict[AnomalyKey, AnomalyDecision] = field(default_factory=dict)
    # New-issue milestones waiting until their evidence is available.
    pending_issues: list[Episode] = field(default_factory=list)
    known_issues: list[Episode] = field(default_factory=list)
    # When each standalone new-issue point observation closes.
    point_closes: list[tuple[Minute, Episode]] = field(default_factory=list)


@dataclass
class Checkpoint:
    """An evaluator's state with the measurements it needs to resume."""

    series: dict[SeriesKey, MinuteSeries]
    # Shapes the next run's daily shapes may not cover; see OrgEvaluator.shape_support.
    shapes: dict[SeriesKey, SeriesShape]
    state: EvaluatorState
    # Rejections since the last run. Never stored: the caller persists them with the run.
    rejections: list[Rejection] = field(default_factory=list)

    def open_anomalies(self) -> dict[int, frozenset[AnomalyKey]]:
        """Anomalies published as open, keyed by the project they were published for."""
        by_project: dict[int, set[AnomalyKey]] = defaultdict(set)
        for decision in self.state.published.values():
            if not decision.is_resolved:
                by_project[decision.project_id].add(decision.group_key)
        return {project_id: frozenset(keys) for project_id, keys in by_project.items()}


def evaluate_org(
    *,
    rows: Sequence[SeriesRow[Minute]],
    shapes: Mapping[SeriesKey, SeriesShape],
    start: Minute,
    end: Minute,
    footprints: FootprintSource,
    projects: Iterable[int],
    new_issues: Sequence[Episode] = (),
) -> Sequence[AnomalyDecision]:
    """Evaluate [start, end), using earlier minute rows to warm the model (UTC)."""
    return OrgEvaluator(footprints, projects=projects).advance(
        rows=rows, shapes=shapes, start=start, end=end, new_issues=new_issues
    )


class Admission:
    """Decide which opened episodes are unusual enough to report, and promote routine ones
    once they grow, last, cause harm, or are vouched for by a new issue."""

    def __init__(
        self,
        novelty: Novelty,
        deviations: DeviationTracker,
        state: AdmissionState,
        *,
        enabled: bool,
        rejections: list[Rejection] | None = None,
    ) -> None:
        self.novelty = novelty
        self.deviations = deviations
        self.state = state
        self.enabled = enabled
        self.rejections = rejections if rejections is not None else []

    def judge(self, minute: Minute, proposed: Sequence[EpisodeAction]) -> list[EpisodeAction]:
        """Demote opens that aren't unusual to routine, promote routine episodes whose
        escalation is unusual, and drop other updates to routine episodes."""
        if not self.enabled:
            return list(proposed)
        state = self.state
        actions: list[EpisodeAction] = []
        for action_kind, episode in proposed:
            key = episode.key
            if action_kind == "open":
                verdict = self.novelty.judge(episode, size_of(episode.open_ratio), minute)
                service_harm = state.harm.get(service_of(episode.series_key), ())
                if not verdict.unusual and not _has_nearby_harm(episode, minute, service_harm):
                    state.routine[key] = episode
                    action_kind = "routine"
            elif action_kind in ("close", "expire"):
                if key in state.routine:
                    # Ended without ever being promoted: detected, but never reported.
                    self.rejections.append(
                        _rejection("routine", episode, episode.ended_at or minute)
                    )
                self.forget([key])
            elif key in state.routine:
                if action_kind == "escalate":
                    escalated_at, escalated_ratio = episode.escalations[-1]
                    verdict = self.novelty.judge(episode, size_of(escalated_ratio), minute)
                    if verdict.unusual:
                        episode.open_ratio = escalated_ratio
                        episode.unusual_since = escalated_at
                        actions.append(self._promote(episode, minute))
                continue
            actions.append((action_kind, episode))
        return actions

    def note_harm(self, episodes: Iterable[Episode]) -> None:
        for episode in episodes:
            if _is_harm(episode):
                self.state.harm.setdefault(service_of(episode.series_key), []).append(episode)

    def promote(
        self,
        minute: Minute,
        new_episodes: Sequence[Episode],
        new_failures: Sequence[Episode],
        known_issues: Sequence[Episode],
    ) -> list[EpisodeAction]:
        if not self.state.routine:
            return []
        actions: list[EpisodeAction] = []
        new_harm = [episode for episode in (*new_episodes, *new_failures) if _is_harm(episode)]
        vouches: dict[Service, list[Episode]] = defaultdict(list)
        for episode in known_issues:
            vouches[service_of(episode.series_key)].append(episode)
        for episode in list(self.state.routine.values()):
            if episode.ended_at is not None:
                continue
            if _has_nearby_harm(episode, minute, new_harm) or self._lasted_unusually(
                episode, minute
            ):
                actions.append(self._promote(episode, minute))
                continue
            if (
                episode.series_key.signal in _VOUCHABLE_SIGNALS
                and not episode.series_key.dim_value
                and any(
                    abs(issue.start - episode.start) <= _VOUCH_WINDOW
                    for issue in vouches.get(service_of(episode.series_key), ())
                )
            ):
                actions.append(self._promote(episode, minute))
        return actions

    def prune(self, context_start: Minute) -> None:
        harm = self.state.harm
        for service, episodes in list(harm.items()):
            recent = [
                episode
                for episode in episodes
                if episode.ended_at is None or episode.ended_at >= context_start
            ]
            if recent:
                harm[service] = recent
            else:
                del harm[service]

    def forget(self, keys: Iterable[EpisodeKey]) -> None:
        for key in keys:
            self.state.routine.pop(key, None)
            self.state.next_duration_check_minutes.pop(key, None)

    def drop_projects(self, keep: set[int]) -> None:
        state = self.state
        self.forget(
            [
                key
                for key in state.routine.keys() | state.next_duration_check_minutes.keys()
                if key.series_key.project_id not in keep
            ]
        )
        for service in [service for service in state.harm if service.project_id not in keep]:
            del state.harm[service]

    def _promote(self, episode: Episode, minute: Minute) -> EpisodeAction:
        self.forget([episode.key])
        episode.detected_at = minute
        return "open", episode

    def _lasted_unusually(self, episode: Episode, minute: Minute) -> bool:
        key = episode.key
        next_check_minutes = self.state.next_duration_check_minutes.get(
            key, _FIRST_DURATION_CHECK_MINUTES
        )
        if (
            episode.change_type == ChangeType.CHANGE_POINT
            or minute - episode.start < next_check_minutes * _MINUTE
            or not self.deviations.has_anomalous_observation(episode, minute)
        ):
            return False
        observed_minutes = self.novelty.observed_duration(episode, minute)
        if observed_minutes < next_check_minutes:
            return False
        # Rejudge after 60, 120, 240, ... observed minutes, not wall-clock gaps.
        self.state.next_duration_check_minutes[key] = 2 * observed_minutes
        return self.novelty.judge_duration(episode, observed_minutes, minute).unusual


class DecisionLog:
    """Project correlated anomaly actions onto the decisions published per anomaly."""

    def __init__(
        self,
        published: dict[AnomalyKey, AnomalyDecision],
        rejections: list[Rejection] | None = None,
    ) -> None:
        self.published = published
        self.rejections = rejections if rejections is not None else []

    def record(self, actions: Sequence[AnomalyAction]) -> list[AnomalyDecision]:
        # A step can both change urgency and merge the same anomaly. Its final action
        # wins; an anomaly merged before it ever qualified must not briefly open.
        final_action_by_anomaly = {action.anomaly.id: action for action in actions}
        decisions = []
        for group_key, action in final_action_by_anomaly.items():
            previous = self.published.get(group_key)
            anomaly = action.anomaly
            if action.kind == "close":
                if previous is None and action.merged_into is None and action.root is not None:
                    # Closed without ever qualifying to be published.
                    self.rejections.append(
                        _rejection("low_evidence", action.root, action.t, anomaly.urgency)
                    )
                if previous is None or previous.is_resolved:
                    continue
                decision = replace(previous, timestamp=action.t, is_resolved=True)
            elif previous is None:
                if (
                    anomaly.urgency == Urgency.LOW
                    and action.independent_count < _MIN_INDEPENDENT_EVIDENCE
                ):
                    continue
                decision = _first_decision(action)
            elif previous.is_resolved or previous.urgency != anomaly.urgency:
                decision = replace(
                    previous, timestamp=action.t, is_resolved=False, urgency=anomaly.urgency
                )
            else:
                continue
            self.published[group_key] = decision
            decisions.append(decision)
        return decisions

    def restate_active(self, minute: Minute) -> list[AnomalyDecision]:
        """Republish currently open anomalies at `minute`."""
        restated = []
        for group_key, decision in self.published.items():
            if not decision.is_resolved:
                self.published[group_key] = decision = replace(decision, timestamp=minute)
                restated.append(decision)
        return restated

    def retain(self, anomaly_keys: Iterable[AnomalyKey]) -> None:
        for group_key in self.published.keys() - set(anomaly_keys):
            del self.published[group_key]

    def drop_projects(
        self, keep: set[int], retired_open: set[AnomalyKey], boundary: Minute
    ) -> list[AnomalyDecision]:
        """Close retired open anomalies at the scope boundary and forget out-of-scope ones.

        The current root may differ from the published owner. Close the original
        lifecycle at the boundary, never migrate it.
        """
        closes = []
        for group_key, decision in list(self.published.items()):
            owner_enabled = decision.project_id in keep
            if group_key in retired_open and owner_enabled and not decision.is_resolved:
                closes.append(replace(decision, timestamp=boundary, is_resolved=True))
            if group_key in retired_open or not owner_enabled:
                del self.published[group_key]
        return closes


class OrgEvaluator:
    """Own the shared streaming state for one organization's ordered evaluation windows."""

    def __init__(
        self,
        footprints: FootprintSource,
        *,
        projects: Iterable[int],
        config: EvaluatorConfig | None = None,
        checkpoint: Checkpoint | None = None,
    ) -> None:
        # Project IDs with an enabled detector, in a deterministic processing order.
        self.projects: tuple[int, ...] = tuple(sorted(set(projects)))
        self.config = config or EvaluatorConfig()
        checkpoint = checkpoint or Checkpoint({}, {}, EvaluatorState())
        # Every component reads these same measurement mappings.
        self.series = checkpoint.series
        self.shapes = checkpoint.shapes
        self.state = state = checkpoint.state
        self.baseline = Baseline(self.shapes)
        self.deviations = DeviationTracker(self.series, self.baseline, state=state.deviations)
        self.rate_shifts = RateShiftTracker(self.series, self.baseline, state=state.rate_shifts)
        self.correlator = Correlator(footprints, series=self.series, state=state.correlation)
        self.novelty = Novelty(state=state.novelty)
        # Filled as admission and the decision log reject changes; drained by the caller.
        self.rejections: list[Rejection] = []
        self.admission = Admission(
            self.novelty,
            self.deviations,
            state.admission,
            enabled=self.config.novelty_admission,
            rejections=self.rejections,
        )
        self.decision_log = DecisionLog(state.published, self.rejections)

    @property
    def next_minute(self) -> Minute | None:
        return self.state.next_minute

    def advance(
        self,
        *,
        rows: Sequence[SeriesRow[Minute]],
        shapes: Mapping[SeriesKey, SeriesShape],
        start: Minute,
        end: Minute,
        new_issues: Sequence[Episode] = (),
    ) -> Sequence[AnomalyDecision]:
        """Evaluate [start, end) in UTC. Earlier rows warm the model; rows already evaluated
        are ignored. A cold start restates the active anomalies at `start`."""
        if start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0):
            raise ValueError("Evaluation bounds must be UTC datetimes")
        if start >= end:
            return []

        # Insert a whole minute at a time. This keeps detection, novelty exposure and
        # quality exclusions causal, regardless of where polling batches are split.
        next_minute = self.state.next_minute
        rows_by_minute: dict[Minute, list[SeriesRow[Minute]]] = defaultdict(list)
        for row in rows:
            if (
                row.key.project_id in self.projects
                and row.ts < end
                and (next_minute is None or row.ts >= next_minute)
            ):
                rows_by_minute[row.ts].append(row)
        self.shapes.update(
            (key, shape) for key, shape in shapes.items() if key.project_id in self.projects
        )
        self._queue_issues(
            [episode for episode in new_issues if episode.series_key.project_id in self.projects]
        )

        first_publish_minute = _minute_ceiling(start)
        cold_start = next_minute is None
        first_issue_minute = first_publish_minute
        if self.state.pending_issues:
            first_issue_minute = _minute_ceiling(_available_at(self.state.pending_issues[0]))
        minute = next_minute or min(
            first_publish_minute,
            min(rows_by_minute, default=first_publish_minute),
            first_issue_minute,
        )
        while minute < first_publish_minute and minute < end:
            self._step(minute, rows_by_minute.pop(minute, ()))
            minute += _MINUTE

        decisions: list[AnomalyDecision] = []
        if cold_start and minute < end:
            # Publish the active state after processing the boundary tick, not a warmup
            # incident that resolves on the boundary or an intermediate severity.
            self._step(minute, rows_by_minute.pop(minute, ()))
            decisions.extend(self.decision_log.restate_active(minute))
            minute += _MINUTE
        while minute < end:
            decisions.extend(self._step(minute, rows_by_minute.pop(minute, ())))
            minute += _MINUTE
        self.state.next_minute = minute
        return decisions

    def expire(self, at: Minute, episodes: Sequence[Episode]) -> list[AnomalyDecision]:
        """Publish the effect of episodes that ended without observing recovery."""
        expirations: list[EpisodeAction] = [("expire", episode) for episode in episodes]
        return self.decision_log.record(
            self.correlator.step(at, self.admission.judge(at, expirations))
        )

    def forget_series(self, keys: Iterable[SeriesKey]) -> None:
        """Forget measurements and detector state of series, keeping novelty and correlation
        context on their own horizons."""
        forgotten = set(keys)
        for key in forgotten:
            self.series.pop(key, None)
        self.deviations.forget(forgotten)
        self.rate_shifts.forget(forgotten)

    def drop_projects(self, keep: set[int], boundary: Minute) -> list[AnomalyDecision]:
        """Forget projects whose detectors were disabled.

        Close, at `boundary`, published anomalies of enabled projects that touched them.
        Anomalies published for a disabled project are forgotten: its detector no longer
        receives decisions.
        """
        self.projects = tuple(project_id for project_id in self.projects if project_id in keep)
        for measurements in (self.series, self.shapes):
            for key in [key for key in measurements if key.project_id not in keep]:
                del measurements[key]
        self.deviations.drop_projects(keep)
        self.rate_shifts.drop_projects(keep)
        self.novelty.forget([key for key in self.novelty.keys() if key.project_id not in keep])
        self.admission.drop_projects(keep)
        state = self.state
        for queue in (state.pending_issues, state.known_issues):
            queue[:] = [episode for episode in queue if episode.series_key.project_id in keep]
        state.point_closes[:] = [
            (ts, episode)
            for ts, episode in state.point_closes
            if episode.series_key.project_id in keep
        ]
        owners = {key: decision.project_id for key, decision in state.published.items()}
        retired, demoted = self.correlator.drop_projects(keep, owners)
        self.admission.forget(demoted)
        retired_open = {key for key, anomaly in retired.items() if anomaly.closed_at is None}
        closes = self.decision_log.drop_projects(keep, retired_open, boundary)
        for anomaly_id in retired:
            state.published.pop(anomaly_id, None)
        return closes

    def shape_support(self) -> dict[SeriesKey, SeriesShape]:
        """Shapes that live anchors need beyond the next run's daily shapes.

        A series can leave the daily build while its episode is open: slices leave the
        history it collects, and environments leave its capped, differently windowed
        discovery. The next run's daily shapes replace these by key, so only omitted
        series keep them.
        """
        return {
            key: shape
            for key, state in self.deviations.state.series_states.items()
            if state.active_episode is not None
            and state.frozen_baseline is not None
            and (shape := self.shapes.get(key)) is not None
        }

    def _queue_issues(self, episodes: Sequence[Episode]) -> None:
        if not episodes:
            return
        state = self.state
        # A low-impact vouch and a later standalone crossing are different milestones
        # of the same episode; only repeated reports of the same milestone are duplicates.
        seen = {
            (episode.key, _is_standalone_issue(episode))
            for episode in (*state.known_issues, *state.pending_issues)
        }
        for episode in episodes:
            key = (episode.key, _is_standalone_issue(episode))
            if episode.change_type != ChangeType.NEW_FAILURE_MODE or key in seen:
                continue
            if state.next_minute and _available_at(episode) < state.next_minute - CONTEXT_HORIZON:
                continue
            seen.add(key)
            state.pending_issues.append(episode.replace(ended_at=None, escalations=[]))
        state.pending_issues.sort(key=lambda episode: (_available_at(episode), episode.key))

    def _step(self, minute: Minute, rows: Sequence[SeriesRow[Minute]]) -> list[AnomalyDecision]:
        state = self.state
        if minute.minute == 0:
            self._prune_context(minute)
            if minute.hour == 0:
                if self.config.shared_dependencies:
                    self.correlator.shared = learn_shared_dependencies(
                        state.novelty.history,
                        minute,
                        coverage=state.novelty.coverage,
                        complete_since=state.novelty.complete_since,
                    )
                else:
                    self.correlator.shared = SharedDependencies()

        proposed = self._evaluate_measurements(minute, rows)
        opened = [episode for kind, episode in proposed if kind == "open"]
        self.admission.note_harm(opened)
        actions = self.admission.judge(minute, proposed)

        # Issues are known only once their evidence is available, never at first seen.
        available_issue_count = bisect_right(state.pending_issues, minute, key=_available_at)
        available_issues = state.pending_issues[:available_issue_count]
        del state.pending_issues[:available_issue_count]
        state.known_issues.extend(available_issues)
        # The producer also supplies vouch-only issues below the standalone impact threshold.
        standalone_failures = [
            episode for episode in available_issues if _is_standalone_issue(episode)
        ]
        self.admission.note_harm(standalone_failures)
        for episode in standalone_failures:
            # The lifetime runs from availability, so an issue reported late to a resumed
            # evaluator closes when a cold replay would close it, or is only context.
            closes_at = _minute_ceiling(_available_at(episode)) + _POINT_LIFETIME
            if closes_at <= minute:
                episode.ended_at = closes_at
                continue
            actions.append(("open", episode))
            insort(state.point_closes, (closes_at, episode), key=lambda item: item[0])
        actions.extend(
            self.admission.promote(minute, opened, standalone_failures, state.known_issues)
        )
        # Record opens only after judging them, so every judgment this minute sees the same
        # prior, even for peers whose opens are backdated. Promotions aren't recorded again.
        for episode in opened:
            self.novelty.record(episode)

        # A new failure mode is a point observation. Other members, if any, still
        # hold its anomaly open until they end.
        due_close_count = bisect_right(state.point_closes, minute, key=lambda item: item[0])
        for _, episode in state.point_closes[:due_close_count]:
            episode.ended_at = minute
            actions.append(("close", episode))
        del state.point_closes[:due_close_count]

        return self.decision_log.record(self.correlator.step(minute, actions))

    def _evaluate_measurements(
        self, minute: Minute, rows: Sequence[SeriesRow[Minute]]
    ) -> list[EpisodeAction]:
        """Advance every detector by one minute: series changes first, then rate shifts,
        each in its watch order. Correlation can use this order to break ties."""
        deviations, rate_shifts = self.deviations, self.rate_shifts
        measurements = build(rows)
        discovered = {key.project_id for key in measurements.keys() - self.series.keys()}
        for key, values in measurements.items():
            self.series.setdefault(key, {}).update(values)
        for project_id in self.projects:
            if project_id in discovered:
                deviations.refresh(project_id=project_id)
                if self.config.rate_shifts:
                    rate_shifts.refresh(project_id=project_id)
            if minute.minute == 0:
                deviations.update_quality_exclusions(minute, project_id=project_id)
                deviations.prune_ratio_priors(hour_of(minute), project_id=project_id)

        for key in measurements:
            if deviations.has_novelty_observation(key, minute):
                self.novelty.observe(key, minute)

        actions = deviations.step(minute)
        if not self.config.rate_shifts:
            return actions + self._expire_rate_shifts(minute)
        for key in rate_shifts.state:
            if (series_state := deviations.state.series_states.get(key)) and (
                episode := series_state.active_episode
            ):
                rate_shifts.note_spike(episode, minute)
        actions.extend(rate_shifts.step(minute))
        return actions

    def _expire_rate_shifts(self, minute: Minute) -> list[EpisodeAction]:
        expired: list[EpisodeAction] = [
            ("expire", episode)
            for key in sorted(self.rate_shifts.open_keys())
            if (episode := self.rate_shifts.expire(key, minute)) is not None
        ]
        self.rate_shifts.forget(list(self.rate_shifts.state))
        return expired

    def _prune_context(self, minute: Minute) -> None:
        context_start = minute - CONTEXT_HORIZON
        self.state.known_issues[:] = [
            issue for issue in self.state.known_issues if _available_at(issue) >= context_start
        ]
        self.admission.prune(context_start)
        self.novelty.prune(minute)
        self.correlator.prune(minute)
        self.decision_log.retain(anomaly.id for anomaly in self.correlator.anomalies)


def _has_nearby_harm(episode: Episode, minute: Minute, harms: Sequence[Episode]) -> bool:
    # Routine dependencies can be causal; routine endpoints are symptoms. Errors
    # don't vouch for other recurring errors.
    if _is_harm(episode) or episode.series_key.signal not in _HARM_PROMOTABLE_SIGNALS:
        return False
    earliest_harm = episode.start - _HARM_WINDOW
    latest_harm = episode.ended_at or minute
    return any(
        _is_harm(harm)
        and service_of(harm.series_key) == service_of(episode.series_key)
        and earliest_harm <= harm.start <= latest_harm
        and (harm.ended_at is None or harm.ended_at >= earliest_harm)
        for harm in harms
    )


def _first_decision(action: AnomalyAction) -> AnomalyDecision:
    root = action.root
    assert root is not None  # Correlator.step attaches the final root to every action.
    title = _PUBLIC_TITLES.get(root.series_key.signal, "Unexpected change detected")
    if root.series_key.metric == Metric.FAILURE_RATE:
        title = "More requests failed"
    evidence = AnomalyEvidence(
        signal=root.series_key.signal,
        change_type=root.change_type,
        started_at=root.start.isoformat(),
        metric=root.series_key.metric,
        series=series_query(root.series_key),
    )
    if isfinite(root.actual):
        evidence["actual"] = root.actual
    if isfinite(root.expected):
        evidence["expected"] = root.expected
    if isfinite(root.confidence):
        evidence["confidence"] = root.confidence
    if root.series_key.dim_value:
        evidence["dimension_value"] = root.series_key.dim_value
    return AnomalyDecision(
        group_key=action.anomaly.id,
        project_id=root.series_key.project_id,
        timestamp=action.t,
        urgency=action.anomaly.urgency,
        is_resolved=False,
        title=title,
        evidence=evidence,
        env=root.series_key.env,
    )


_PUBLIC_TITLES = {
    Signal.ERROR_RATE: "Error rate increased",
    Signal.FAILED_RATE: "More requests failed",
    Signal.ERRORS: "Errors increased",
    Signal.REQUESTS: "Request volume dropped",
    Signal.ENDPOINTS: "Endpoint latency increased",
    Signal.OUTBOUND_DB: "Database latency increased",
    Signal.OUTBOUND_HTTP: "Outbound request latency increased",
    Signal.NEW_ISSUE: "New failure detected",
}


def _minute_ceiling(t: datetime) -> Minute:
    minute = Minute(t.replace(second=0, microsecond=0))
    return minute if minute == t else minute + _MINUTE


def _available_at(episode: Episode) -> Minute:
    return max(episode.start, episode.detected_at or episode.start)


def _is_standalone_issue(episode: Episode) -> bool:
    """New-issue episodes carry their standalone impact threshold as `expected`; below it
    they only vouch for other changes."""
    return episode.actual >= episode.expected


def _is_harm(episode: Episode) -> bool:
    return (
        episode.series_key.signal in ERROR_SIGNALS
        or episode.series_key.metric == Metric.FAILURE_RATE
    )
