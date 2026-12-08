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
    MAX_RELATED_CHANGES,
    AnomalyKey,
    ChangeType,
    Episode,
    EpisodeAction,
    EpisodeKey,
    Metric,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    Urgency,
)
from sentry.anomaly_detection.correlation.correlator import (
    AnomalyAction,
    CorrelationState,
    Correlator,
    FootprintSource,
    episode_key,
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
from sentry.anomaly_detection.evaluation.series import Series, build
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


class RelatedChange(AnomalyEvidence):
    """Another change the correlator grouped with the root, in any service of the organization."""

    project_id: int
    environment: str  # Empty means no environment.
    # Routine members supply context without counting as independent evidence.
    novelty: Literal["unusual", "routine"]


class ProjectEvidence(TypedDict):
    project_id: int
    # Each class has the same ID across projects in this snapshot. Keep every ID for the
    # omitted count. Only the top six per project can reach Seer after access filtering.
    changes_by_class: dict[str, tuple[int, RelatedChange] | None]
    issue_ids: list[int]


@dataclass(frozen=True)
class AnomalyDecision:
    group_key: AnomalyKey
    project_id: int
    timestamp: datetime
    urgency: Urgency
    is_resolved: bool
    # Not sent to Seer, which reads the signal and the series instead.
    title: str
    evidence: AnomalyEvidence
    env: str  # Empty means no environment.
    project_evidence: list[ProjectEvidence] = field(default_factory=list)

    @property
    def related_count(self) -> int:
        return len(
            {key for project in self.project_evidence for key in project["changes_by_class"]}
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

    next_minute: datetime | None = None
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
    point_closes: list[tuple[datetime, Episode]] = field(default_factory=list)


@dataclass
class Checkpoint:
    """An evaluator's state with the measurements it needs to resume."""

    series: dict[SeriesKey, Series]
    # Shapes the next run's daily shapes may not cover; see OrgEvaluator.shape_support.
    shapes: dict[SeriesKey, SeriesShape]
    state: EvaluatorState

    def open_anomalies(self) -> dict[int, frozenset[AnomalyKey]]:
        """Anomalies published as open, keyed by the project they were published for."""
        by_project: dict[int, set[AnomalyKey]] = defaultdict(set)
        for decision in self.state.published.values():
            if not decision.is_resolved:
                by_project[decision.project_id].add(decision.group_key)
        return {project_id: frozenset(keys) for project_id, keys in by_project.items()}


def evaluate_org(
    *,
    rows: Sequence[SeriesRow],
    shapes: Mapping[SeriesKey, SeriesShape],
    start: datetime,
    end: datetime,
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
    ) -> None:
        self.novelty = novelty
        self.deviations = deviations
        self.state = state
        self.enabled = enabled

    def judge(self, minute: datetime, proposed: Sequence[EpisodeAction]) -> list[EpisodeAction]:
        """Demote opens that aren't unusual to routine, promote routine episodes whose
        escalation is unusual, and drop other updates to routine episodes."""
        if not self.enabled:
            return list(proposed)
        state = self.state
        actions: list[EpisodeAction] = []
        for action_kind, episode in proposed:
            key = episode_key(episode)
            if action_kind == "open":
                verdict = self.novelty.judge(episode, size_of(episode.open_ratio), minute)
                service_harm = state.harm.get(service_of(episode.key), ())
                if not verdict.unusual and not _has_nearby_harm(episode, minute, service_harm):
                    state.routine[key] = episode
                    action_kind = "routine"
            elif action_kind in ("close", "expire"):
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
                self.state.harm.setdefault(service_of(episode.key), []).append(episode)

    def promote(
        self,
        minute: datetime,
        new_episodes: Sequence[Episode],
        new_failures: Sequence[Episode],
        known_issues: Sequence[Episode],
    ) -> tuple[list[EpisodeAction], dict[EpisodeKey, tuple[int, ...]]]:
        if not self.state.routine:
            return [], {}
        actions: list[EpisodeAction] = []
        vouched_by: dict[EpisodeKey, tuple[int, ...]] = {}
        new_harm = [episode for episode in (*new_episodes, *new_failures) if _is_harm(episode)]
        vouches: dict[Service, list[Episode]] = defaultdict(list)
        for episode in known_issues:
            vouches[service_of(episode.key)].append(episode)
        for episode in list(self.state.routine.values()):
            if episode.ended_at is not None:
                continue
            if _has_nearby_harm(episode, minute, new_harm) or self._lasted_unusually(
                episode, minute
            ):
                actions.append(self._promote(episode, minute))
                continue
            if episode.key.signal not in _VOUCHABLE_SIGNALS or episode.key.dim_value:
                continue
            matching = [
                issue
                for issue in vouches.get(service_of(episode.key), ())
                if abs(issue.start - episode.start) <= _VOUCH_WINDOW
            ]
            if matching:
                # A low-impact issue can make a recurring error spike worth investigating
                # without becoming an anomaly member itself. Keep its IDs with that spike.
                vouched_by[episode_key(episode)] = tuple(
                    sorted({issue_id for issue in matching for issue_id in issue.issue_ids})
                )
                actions.append(self._promote(episode, minute))
        return actions, vouched_by

    def prune(self, context_start: datetime) -> None:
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

    def _promote(self, episode: Episode, minute: datetime) -> EpisodeAction:
        self.forget([episode_key(episode)])
        episode.detected_at = minute
        return "open", episode

    def _lasted_unusually(self, episode: Episode, minute: datetime) -> bool:
        key = episode_key(episode)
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

    def __init__(self, published: dict[AnomalyKey, AnomalyDecision]) -> None:
        self.published = published

    def record(self, actions: Sequence[AnomalyAction]) -> list[AnomalyDecision]:
        # A step can both change urgency and merge the same anomaly. Its final action
        # wins; an anomaly merged before it ever qualified must not briefly open.
        final_action_by_anomaly = {action.anomaly.id: action for action in actions}
        decisions = []
        for group_key, action in final_action_by_anomaly.items():
            previous = self.published.get(group_key)
            anomaly = action.anomaly
            if action.kind == "close":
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

    def restate_active(self, minute: datetime) -> list[AnomalyDecision]:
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
        self, keep: set[int], retired_open: set[AnomalyKey], boundary: datetime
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
        self.admission = Admission(
            self.novelty,
            self.deviations,
            state.admission,
            enabled=self.config.novelty_admission,
        )
        self.decision_log = DecisionLog(state.published)

    @property
    def next_minute(self) -> datetime | None:
        return self.state.next_minute

    def advance(
        self,
        *,
        rows: Sequence[SeriesRow],
        shapes: Mapping[SeriesKey, SeriesShape],
        start: datetime,
        end: datetime,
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
        rows_by_minute: dict[datetime, list[SeriesRow]] = defaultdict(list)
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
            [episode for episode in new_issues if episode.key.project_id in self.projects]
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

    def expire(self, at: datetime, episodes: Sequence[Episode]) -> list[AnomalyDecision]:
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

    def drop_projects(self, keep: set[int], boundary: datetime) -> list[AnomalyDecision]:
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
            queue[:] = [episode for episode in queue if episode.key.project_id in keep]
        state.point_closes[:] = [
            (ts, episode) for ts, episode in state.point_closes if episode.key.project_id in keep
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
            (episode_key(episode), _is_standalone_issue(episode))
            for episode in (*state.known_issues, *state.pending_issues)
        }
        for episode in episodes:
            key = (episode_key(episode), _is_standalone_issue(episode))
            if episode.change_type != ChangeType.NEW_FAILURE_MODE or key in seen:
                continue
            if state.next_minute and _available_at(episode) < state.next_minute - CONTEXT_HORIZON:
                continue
            seen.add(key)
            state.pending_issues.append(episode.replace(ended_at=None, escalations=[]))
        state.pending_issues.sort(
            key=lambda episode: (_available_at(episode), episode_key(episode))
        )

    def _step(self, minute: datetime, rows: Sequence[SeriesRow]) -> list[AnomalyDecision]:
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
        promotions, vouched_by = self.admission.promote(
            minute, opened, standalone_failures, state.known_issues
        )
        actions.extend(promotions)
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

        return self.decision_log.record(
            self.correlator.step(minute, actions, vouched_by=vouched_by)
        )

    def _evaluate_measurements(
        self, minute: datetime, rows: Sequence[SeriesRow]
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
                deviations.prune_ratio_priors(minute, project_id=project_id)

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

    def _expire_rate_shifts(self, minute: datetime) -> list[EpisodeAction]:
        expired: list[EpisodeAction] = [
            ("expire", episode)
            for key in sorted(self.rate_shifts.open_keys())
            if (episode := self.rate_shifts.expire(key, minute)) is not None
        ]
        self.rate_shifts.forget(list(self.rate_shifts.state))
        return expired

    def _prune_context(self, minute: datetime) -> None:
        context_start = minute - CONTEXT_HORIZON
        self.state.known_issues[:] = [
            issue for issue in self.state.known_issues if _available_at(issue) >= context_start
        ]
        self.admission.prune(context_start)
        self.novelty.prune(minute)
        self.correlator.prune(minute)
        self.decision_log.retain(anomaly.id for anomaly in self.correlator.anomalies)


def _has_nearby_harm(episode: Episode, minute: datetime, harms: Sequence[Episode]) -> bool:
    # Routine dependencies can be causal; routine endpoints are symptoms. Errors
    # don't vouch for other recurring errors.
    if _is_harm(episode) or episode.key.signal not in _HARM_PROMOTABLE_SIGNALS:
        return False
    earliest_harm = episode.start - _HARM_WINDOW
    latest_harm = episode.ended_at or minute
    return any(
        _is_harm(harm)
        and service_of(harm.key) == service_of(episode.key)
        and earliest_harm <= harm.start <= latest_harm
        and (harm.ended_at is None or harm.ended_at >= earliest_harm)
        for harm in harms
    )


def _first_decision(action: AnomalyAction) -> AnomalyDecision:
    root = action.root
    assert root is not None  # Correlator.step attaches the final root to every action.
    title = _PUBLIC_TITLES.get(root.key.signal, "Unexpected change detected")
    if root.key.metric == Metric.FAILURE_RATE:
        title = "More requests failed"
    return AnomalyDecision(
        group_key=action.anomaly.id,
        project_id=root.key.project_id,
        timestamp=action.t,
        urgency=action.anomaly.urgency,
        is_resolved=False,
        title=title,
        evidence=_evidence(root),
        env=root.key.env,
        project_evidence=_project_evidence(action, root),
    )


def _project_evidence(action: AnomalyAction, root: Episode) -> list[ProjectEvidence]:
    """Keep each project's best candidates until the worker resolves the account's grants."""
    members = action.anomaly.members
    issues_by_project: dict[int, set[int]] = defaultdict(set)
    for member in members.values():
        issues_by_project[member.episode.key.project_id].update(member.driving_issue_ids)
    projects = {
        project_id: ProjectEvidence(
            project_id=project_id, changes_by_class={}, issue_ids=sorted(issue_ids)
        )
        for project_id, issue_ids in issues_by_project.items()
    }
    root_key = episode_key(root)
    root_class = (
        Correlator.representative(action.anomaly, members[root_key])
        if root_key in members
        else root_key
    )
    # The representative identifies aliases by episode key. A routine change can represent
    # an unusual one, so rank the actual signals before picking one per class and project.
    ranked = sorted(members.values(), key=lambda member: (member.routine, -size_of(member.ratio)))
    class_ids: dict[EpisodeKey, str] = {}
    for rank, member in enumerate(ranked):
        representative = Correlator.representative(action.anomaly, member)
        if representative == root_class:
            continue
        class_id = class_ids.setdefault(representative, str(rank))
        changes = projects[member.episode.key.project_id]["changes_by_class"]
        if class_id in changes:
            continue
        change = None
        if len(changes) < MAX_RELATED_CHANGES:
            evidence = RelatedChange(
                **_evidence(member.episode),
                project_id=member.episode.key.project_id,
                environment=member.episode.key.env,
                novelty="routine" if member.routine else "unusual",
            )
            change = (rank, evidence)
        changes[class_id] = change
    return list(projects.values())


def _evidence(episode: Episode) -> AnomalyEvidence:
    evidence = AnomalyEvidence(
        signal=episode.key.signal,
        change_type=episode.change_type,
        started_at=episode.start.isoformat(),
        metric=episode.key.metric,
        series=series_query(episode.key),
    )
    if isfinite(episode.actual):
        evidence["actual"] = episode.actual
    if isfinite(episode.expected):
        evidence["expected"] = episode.expected
    if isfinite(episode.confidence):
        evidence["confidence"] = episode.confidence
    if episode.key.dim_value:
        evidence["dimension_value"] = episode.key.dim_value
    return evidence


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


def _minute_ceiling(t: datetime) -> datetime:
    minute = t.replace(second=0, microsecond=0)
    return minute if minute == t else minute + _MINUTE


def _available_at(episode: Episode) -> datetime:
    return max(episode.start, episode.detected_at or episode.start)


def _is_standalone_issue(episode: Episode) -> bool:
    """New-issue episodes carry their standalone impact threshold as `expected`; below it
    they only vouch for other changes."""
    return episode.actual >= episode.expected


def _is_harm(episode: Episode) -> bool:
    return episode.key.signal in ERROR_SIGNALS or episode.key.metric == Metric.FAILURE_RATE
