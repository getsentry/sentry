"""Causal, per-organization anomaly evaluation and public decision projection."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from math import isfinite
from typing import NotRequired, TypedDict

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    EpisodeAction,
    EpisodeKey,
    Metric,
    NoveltyEvidence,
    SeriesKey,
    SeriesRow,
    Service,
    Signal,
    Urgency,
)
from sentry.anomaly_detection.correlation import shared_dependencies
from sentry.anomaly_detection.correlation.correlator import (
    ERROR_SIGNALS,
    AnomalyAction,
    CorrelationState,
    Correlator,
    FootprintSource,
    episode_key,
)
from sentry.anomaly_detection.correlation.footprint import service_of
from sentry.anomaly_detection.correlation.shared_dependencies import SharedDeps
from sentry.anomaly_detection.evaluation.baseline import Baseline
from sentry.anomaly_detection.evaluation.novelty import Novelty, NoveltyState, size_of
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftState, RateShiftTracker
from sentry.anomaly_detection.evaluation.series import Series, build
from sentry.anomaly_detection.evaluation.series_history import SeriesHistory, SeriesHistoryState

_MINUTE = timedelta(minutes=1)
_HARM_WINDOW = timedelta(minutes=10)
_VOUCH_WINDOW = timedelta(minutes=30)
_POINT_LIFETIME = timedelta(minutes=30)
# Observed minutes before a routine episode's duration is first judged.
_FIRST_DURATION_LOOK = 60.0
CONTEXT_HORIZON = timedelta(hours=6)
_HARM_PROMOTES = frozenset({Signal.OUTBOUND_DB, Signal.OUTBOUND_HTTP})
_VOUCH_SIGNALS = frozenset({Signal.ERROR_RATE, Signal.FAILED_RATE, Signal.ERRORS})


class AnomalyEvidence(TypedDict):
    """Occurrence evidence. Only project-scoped facts about the root change, never
    dimensions, other services or free-form issue evidence."""

    signal: str  # The root's Signal, or "other" for signals without a public description.
    change_type: ChangeType
    started_at: str  # ISO 8601, naive UTC.
    actual: NotRequired[float]
    expected: NotRequired[float]
    confidence: NotRequired[float]


@dataclass(frozen=True)
class AnomalyDecision:
    group_key: AnomalyKey
    project_id: int
    timestamp: datetime
    urgency: Urgency
    is_resolved: bool
    title: str
    evidence: AnomalyEvidence
    env: str  # Empty means no environment.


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
    next_look: dict[EpisodeKey, float] = field(default_factory=dict)
    # Recent failures by service, which make routine dependency changes worth reporting.
    harm: dict[Service, list[Episode]] = field(default_factory=dict)


@dataclass
class EvaluatorState:
    """Everything an organization evaluator carries between runs, besides measurements."""

    next_minute: datetime | None = None
    series_history: SeriesHistoryState = field(default_factory=SeriesHistoryState)
    rate_shifts: dict[SeriesKey, RateShiftState] = field(default_factory=dict)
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
    hourly: dict[SeriesKey, Series]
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
    hourly_rows: Sequence[SeriesRow],
    start: datetime,
    end: datetime,
    footprints: FootprintSource,
    projects: Iterable[int],
    new_issues: Sequence[Episode] = (),
) -> Sequence[AnomalyDecision]:
    """Evaluate [start, end), using earlier minute rows to warm the model (naive UTC)."""
    return OrgEvaluator(footprints, projects=projects).advance(
        rows=rows, hourly_rows=hourly_rows, start=start, end=end, new_issues=new_issues
    )


class Admission:
    """Decide which opened episodes are unusual enough to report, and promote routine ones
    once they grow, last, cause harm, or are vouched for by a new issue."""

    def __init__(
        self,
        novelty: Novelty,
        series_history: SeriesHistory,
        state: AdmissionState,
        *,
        enabled: bool,
    ) -> None:
        self.novelty = novelty
        self.series_history = series_history
        self.state = state
        self.enabled = enabled

    def judge(self, minute: datetime, proposed: Sequence[EpisodeAction]) -> list[EpisodeAction]:
        """Judge sizes and retire episodes without recording this minute's opens."""
        if not self.enabled:
            return list(proposed)
        state = self.state
        actions: list[EpisodeAction] = []
        for action_kind, episode in proposed:
            key = episode_key(episode)
            if action_kind == "open":
                verdict = self.novelty.judge(episode, size_of(episode.open_ratio), minute)
                episode.novelty = verdict.as_evidence()
                if not verdict.unusual:
                    service_harm = state.harm.get(service_of(episode.key), ())
                    if _harm_for(episode, minute, service_harm):
                        episode.novelty["harm"] = True
                    else:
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
                        evidence = verdict.as_evidence()
                        evidence["opened_on_escalation"] = True
                        evidence["unusual_since"] = escalated_at
                        actions.append(self._promote(episode, minute, evidence))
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
    ) -> list[EpisodeAction]:
        if not self.state.routine:
            return []
        actions: list[EpisodeAction] = []
        new_harm = [episode for episode in (*new_episodes, *new_failures) if _is_harm(episode)]
        vouches: dict[Service, list[Episode]] = defaultdict(list)
        for episode in known_issues:
            vouches[service_of(episode.key)].append(episode)
        for episode in list(self.state.routine.values()):
            if episode.ended_at is not None:
                continue
            if _harm_for(episode, minute, new_harm):
                actions.append(
                    self._promote(episode, minute, (episode.novelty or {}) | {"harm": True})
                )
                continue
            duration_verdict = self._check_duration(episode, minute)
            if duration_verdict is not None:
                actions.append(self._promote(episode, minute, duration_verdict))
                continue
            if (
                episode.key.signal in _VOUCH_SIGNALS
                and not episode.key.dim_value
                and any(
                    abs(issue.start - episode.start) <= _VOUCH_WINDOW
                    for issue in vouches.get(service_of(episode.key), ())
                )
            ):
                actions.append(
                    self._promote(episode, minute, (episode.novelty or {}) | {"vouched": True})
                )
        return actions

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
            self.state.next_look.pop(key, None)

    def drop_projects(self, keep: set[int]) -> None:
        state = self.state
        self.forget(
            [
                key
                for key in state.routine.keys() | state.next_look.keys()
                if key.series_key.project_id not in keep
            ]
        )
        for service in [service for service in state.harm if service.project_id not in keep]:
            del state.harm[service]

    def _promote(
        self, episode: Episode, minute: datetime, novelty: NoveltyEvidence
    ) -> EpisodeAction:
        self.forget([episode_key(episode)])
        episode.novelty = novelty
        episode.detected_at = minute
        return "open", episode

    def _check_duration(self, episode: Episode, minute: datetime) -> NoveltyEvidence | None:
        key = episode_key(episode)
        next_duration_check = self.state.next_look.get(key, _FIRST_DURATION_LOOK)
        if (
            episode.change_type == ChangeType.CHANGE_POINT
            or minute - episode.start < next_duration_check * _MINUTE
            or not self.series_history.has_anomalous_observation(episode, minute)
        ):
            return None
        observed_minutes = self.novelty.observed_duration(episode, minute)
        if observed_minutes < next_duration_check:
            return None
        # Rejudge after 60, 120, 240, ... observed minutes, not wall-clock gaps.
        self.state.next_look[key] = 2 * observed_minutes
        verdict = self.novelty.judge_duration(episode, observed_minutes, minute)
        if not verdict.unusual:
            return None
        evidence = verdict.as_evidence()
        evidence["opened_on_duration"] = True
        return evidence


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
                if anomaly.urgency == Urgency.LOW and action.independent_count < 2:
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

    def active(self, minute: datetime) -> list[AnomalyDecision]:
        """Currently open anomalies, restated at `minute`."""
        return [
            replace(decision, timestamp=minute)
            for decision in self.published.values()
            if not decision.is_resolved
        ]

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
        # Project IDs with an enabled detector, in a stable scoring order.
        self.projects: tuple[int, ...] = tuple(sorted(set(projects)))
        self.config = config or EvaluatorConfig()
        checkpoint = checkpoint or Checkpoint({}, {}, EvaluatorState())
        # Every component reads these same measurement mappings.
        self.series = checkpoint.series
        self.hourly = checkpoint.hourly
        self.state = state = checkpoint.state
        self.baseline = Baseline(self.hourly)
        self.series_history = SeriesHistory(self.series, self.baseline, state=state.series_history)
        self.rate_shifts = RateShiftTracker(self.series, self.baseline, state=state.rate_shifts)
        self.corr = Correlator(footprints, series=self.series, state=state.correlation)
        self.novelty = Novelty(state=state.novelty)
        self.admission = Admission(
            self.novelty,
            self.series_history,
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
        hourly_rows: Sequence[SeriesRow],
        start: datetime,
        end: datetime,
        new_issues: Sequence[Episode] = (),
    ) -> Sequence[AnomalyDecision]:
        if start.tzinfo is not None or end.tzinfo is not None:
            raise ValueError("Evaluation bounds must be naive UTC datetimes")
        if start >= end:
            return []

        # Insert a whole minute at a time. This keeps detection, novelty exposure and
        # quality exclusions causal, regardless of where polling batches are split.
        next_minute = self.state.next_minute
        rows_by_minute: dict[datetime, list[SeriesRow]] = defaultdict(list)
        for row in rows:
            if (
                row.project_id in self.projects
                and row.ts < end
                and (next_minute is None or row.ts >= next_minute)
            ):
                rows_by_minute[row.ts].append(row)
        self._load_hourly_baselines(hourly_rows, end)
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
            decisions.extend(self.decision_log.active(minute))
            minute += _MINUTE
        while minute < end:
            decisions.extend(self._step(minute, rows_by_minute.pop(minute, ())))
            minute += _MINUTE
        self.state.next_minute = minute
        return decisions

    def expire(self, at: datetime, episodes: Sequence[Episode]) -> list[AnomalyDecision]:
        """Publish the effect of episodes that ended without observing recovery."""
        expirations: list[EpisodeAction] = [("expire", episode) for episode in episodes]
        return self.decision_log.record(self.corr.step(at, self.admission.judge(at, expirations)))

    def forget_series(self, keys: Iterable[SeriesKey]) -> None:
        """Forget measurements and detector state of series, keeping novelty and correlation
        context on their own horizons."""
        forgotten = set(keys)
        for key in forgotten:
            self.series.pop(key, None)
        self.series_history.forget(forgotten)
        self.rate_shifts.forget(forgotten)

    def drop_projects(self, keep: set[int], boundary: datetime) -> list[AnomalyDecision]:
        """Forget projects whose detectors were disabled; close their published anomalies."""
        for measurements in (self.series, self.hourly):
            for key in [key for key in measurements if key.project_id not in keep]:
                del measurements[key]
        self.series_history.drop_projects(keep)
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
        retired, demoted = self.corr.drop_projects(keep, owners)
        self.admission.forget(demoted)
        retired_open = {key for key, anomaly in retired.items() if anomaly.closed_at is None}
        closes = self.decision_log.drop_projects(keep, retired_open, boundary)
        self.decision_log.retain(state.published.keys() - retired.keys())
        return closes

    def hourly_support(self, since: datetime, until: datetime) -> dict[SeriesKey, Series]:
        """Closed hourly values that live slice anchors need from before the cursor.

        The next collection overlays these by key and hour, including explicit missing
        values, so omitted top slices keep their seasonal reference.
        """
        support = {}
        for key, state in self.series_history.state.series_states.items():
            if not (key.dim_value and state.open and state.anchor_level is not None):
                continue
            points: Series = {
                hour: value
                for hour, value in sorted(self.hourly.get(key, {}).items())
                if since <= hour < until
                and hour == hour.replace(minute=0, second=0, microsecond=0)
                and value is not None
            }
            if points:
                support[key] = points
        return support

    def _load_hourly_baselines(self, hourly_rows: Sequence[SeriesRow], end: datetime) -> None:
        scoped_rows = (
            row for row in hourly_rows if row.project_id in self.projects and row.ts < end
        )
        for key, hourly_values in build(scoped_rows).items():
            self.hourly.setdefault(key, {}).update(hourly_values)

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
            state.pending_issues.append(
                episode.replace(evidence=list(episode.evidence), ended_at=None, escalations=[])
            )
        state.pending_issues.sort(
            key=lambda episode: (_available_at(episode), episode_key(episode))
        )

    def _step(self, minute: datetime, rows: Sequence[SeriesRow]) -> list[AnomalyDecision]:
        state = self.state
        if minute.minute == 0:
            self._prune_context(minute)
            if minute.hour == 0:
                if self.config.shared_dependencies:
                    self.corr.shared = shared_dependencies.learn(
                        state.novelty.history,
                        minute,
                        coverage=state.novelty.coverage,
                        complete_since=state.novelty.complete_since,
                    )
                else:
                    self.corr.shared = SharedDeps()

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
        actions.extend(("open", episode) for episode in standalone_failures)
        state.point_closes.extend(
            (minute + _POINT_LIFETIME, episode) for episode in standalone_failures
        )
        actions.extend(
            self.admission.promote(minute, opened, standalone_failures, state.known_issues)
        )
        # Size and duration both use the same prior, even for peers whose opens
        # are backdated. Record only the original detector opens, not promotions.
        for episode in opened:
            self.novelty.record(episode)

        # A new failure mode is a point observation. Other members, if any, still
        # hold its anomaly open until they end.
        due_close_count = bisect_right(state.point_closes, minute, key=lambda item: item[0])
        for _, episode in state.point_closes[:due_close_count]:
            episode.ended_at = minute
            actions.append(("close", episode))
        del state.point_closes[:due_close_count]

        return self.decision_log.record(self.corr.step(minute, actions))

    def _evaluate_measurements(
        self, minute: datetime, rows: Sequence[SeriesRow]
    ) -> list[EpisodeAction]:
        """Advance every detector by one minute: series changes first, then rate shifts,
        each in its watch order. Correlation can use this order to break ties."""
        history, rate_shifts = self.series_history, self.rate_shifts
        measurements = build(rows)
        discovered = {key.project_id for key in measurements.keys() - self.series.keys()}
        for key, values in measurements.items():
            self.series.setdefault(key, {}).update(values)
        for project_id in self.projects:
            if project_id in discovered:
                history.refresh(project_id=project_id)
                if self.config.rate_shifts:
                    rate_shifts.refresh(project_id=project_id)
            if minute.minute == 0:
                history.check_quality(minute, project_id=project_id)
                history.prune_pseudo(minute, project_id=project_id)

        for key in measurements:
            if history.has_novelty_observation(key, minute):
                self.novelty.observe(key, minute)

        actions: list[EpisodeAction] = [
            action
            for key, rule in history.state.watched.items()
            if (action := history.step_series(key, rule, minute))
        ]
        if not self.config.rate_shifts:
            return actions + self._disable_rate_shifts(minute)
        for key in rate_shifts.state:
            if (series_state := history.state.series_states.get(key)) and series_state.open:
                rate_shifts.note_spike(series_state.open, minute)
        actions.extend(rate_shifts.step(minute))
        return actions

    def _disable_rate_shifts(self, minute: datetime) -> list[EpisodeAction]:
        reason = "expired: rate shift detection disabled"
        expired: list[EpisodeAction] = [
            ("expire", episode)
            for key in sorted(self.rate_shifts.open_keys())
            if (episode := self.rate_shifts.expire(key, minute, reason)) is not None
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
        self.corr.prune(minute)
        self.decision_log.retain(anomaly.id for anomaly in self.corr.anomalies)


def _harm_for(episode: Episode, minute: datetime, harms: Sequence[Episode]) -> bool:
    # Routine dependencies can be causal; routine endpoints are symptoms. Errors
    # don't vouch for other recurring errors.
    if _is_harm(episode) or episode.key.signal not in _HARM_PROMOTES:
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
    # Correlation includes trace edges, dimensions, other services and free-form issue
    # evidence. None of those is safe to persist on a project-scoped occurrence.
    signal = str(root.key.signal) if root.key.signal in _PUBLIC_TITLES else "other"
    title = _PUBLIC_TITLES.get(root.key.signal, "Unexpected change detected")
    if root.key.metric == Metric.FAILURE_RATE:
        title = "More requests failed"
    evidence = AnomalyEvidence(
        signal=signal, change_type=root.change_type, started_at=root.start.isoformat()
    )
    if isfinite(root.actual):
        evidence["actual"] = root.actual
    if isfinite(root.expected):
        evidence["expected"] = root.expected
    if isfinite(root.confidence):
        evidence["confidence"] = root.confidence
    return AnomalyDecision(
        group_key=action.anomaly.id,
        project_id=root.key.project_id,
        timestamp=action.t,
        urgency=action.anomaly.urgency,
        is_resolved=False,
        title=title,
        evidence=evidence,
        env=root.key.env,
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


def _minute_ceiling(t: datetime) -> datetime:
    minute = t.replace(second=0, microsecond=0)
    return minute if minute == t else minute + _MINUTE


def _available_at(episode: Episode) -> datetime:
    return max(episode.start, episode.detected_at or episode.start)


def _is_standalone_issue(episode: Episode) -> bool:
    return episode.actual >= episode.expected


def _is_harm(episode: Episode) -> bool:
    return episode.key.signal in ERROR_SIGNALS or episode.key.metric == Metric.FAILURE_RATE
