"""Correlate episodes into anomalies within an organization using structural evidence."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Literal, Protocol

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    EpisodeAction,
    EpisodeKey,
    Metric,
    Minute,
    Promotion,
    SeriesKey,
    Service,
    Signal,
    Urgency,
)
from sentry.anomaly_detection.correlation import call_graph, linking
from sentry.anomaly_detection.correlation.call_graph import CallDirection
from sentry.anomaly_detection.correlation.footprint import (
    DEPENDENCY_SIGNALS,
    ERROR_SIGNALS,
    FOOTPRINT_DEFERRED,
    CallEdge,
    FootprintResult,
    TraceFootprint,
    is_service_wide,
    service_of,
    service_slice_of,
)
from sentry.anomaly_detection.correlation.shared_dependencies import SharedDependencies
from sentry.anomaly_detection.evaluation.novelty import mask_dim, size_of
from sentry.utils import json

# Absolute rise in failure rate (as a fraction of requests) that makes a change failing.
FAILING_RATE_INCREASE = 0.2

AnomalyActionKind = Literal["open", "join", "localize", "urgency", "update", "reopen", "close"]


class FootprintSource(Protocol):
    def footprint(
        self, episode: Episode, detected_at: Minute, observation_end: Minute, /
    ) -> FootprintResult: ...


@dataclass
class CorrelatorConfig:
    # Minimum share of an episode's sampled traces through a slice to count as trace evidence.
    min_trace_share: float = 0.2
    # General timing tolerance: onset gaps, overlaps and restarts within it count as the same.
    tolerance: timedelta = timedelta(minutes=10)
    # Tighter onset gap for timing-only links across signal families or services.
    timing_only_onset_gap: timedelta = timedelta(minutes=5)
    # Same-service changes move together when their series overlap at least
    # `movement_min_overlap` and their binned changes correlate at least
    # `movement_min_correlation`.
    movement_min_overlap: timedelta = timedelta(hours=2)
    movement_min_correlation: float = 0.7
    # How long a closed member can still attract new changes.
    closed_member_grace: timedelta = timedelta(minutes=10)
    # Close an anomaly once every change has ended and it has been quiet this long.
    quiet_period: timedelta = timedelta(minutes=15)
    # Users a failing change reaches beyond expected that make its anomaly high urgency.
    high_urgency_users: float = 50.0
    # A low-urgency slowdown sustained `slow_promote_after` and still at least
    # `slow_promote_ratio` times its expected value becomes medium urgency. None disables it.
    slow_promote_ratio: float | None = 3.0
    slow_promote_after: timedelta = timedelta(minutes=30)
    # An effect must start within this long of its cause's latest onset or escalation.
    effect_window: timedelta | None = timedelta(minutes=60)
    # Forget call-map edges not seen for this long.
    call_map_retention: timedelta = timedelta(days=14)


@dataclass
class MemberState:
    episode: Episode
    ratio: float
    # When the episode became unusual: the escalation admission promoted it on, else its start.
    onset: Minute
    # When the episode was found unusual, by its detector or by admission's promotion.
    detected_at: Minute
    escalated: bool = False
    closed_at: Minute | None = None
    footprint: TraceFootprint | None = None
    # Distinguishes a missing footprint from one not yet loaded.
    footprint_loaded: bool = False
    # Union-find parent among members that are the same evidence; None for a representative.
    alias_parent: EpisodeKey | None = None
    # Supporting evidence only; never counts toward the independent count.
    routine: bool = False


@dataclass
class Anomaly:
    """Correlated change episodes, their root change and the anomaly's lifecycle."""

    id: AnomalyKey
    opened_at: Minute
    root: Episode
    last_activity: Minute
    localization: str
    urgency: Urgency = Urgency.LOW
    closed_at: Minute | None = None
    members: dict[EpisodeKey, MemberState] = field(default_factory=dict)

    @property
    def episodes(self) -> list[Episode]:
        return [member.episode for member in self.members.values()]

    @property
    def driving_issues(self) -> list[int]:
        issues = (issue for episode in self.episodes for issue in sorted(episode.issue_ids))
        return list(dict.fromkeys(issues))

    @property
    def blast_radius(self) -> list[Service]:
        return list(dict.fromkeys(service_of(key.series_key) for key in self.members))


@dataclass
class CorrelationState:
    open_anomalies: dict[AnomalyKey, Anomaly] = field(default_factory=dict)
    closed_anomalies: dict[AnomalyKey, Anomaly] = field(default_factory=dict)
    routine: dict[EpisodeKey, Episode] = field(default_factory=dict)
    edges: Counter[CallEdge] = field(default_factory=Counter)
    edge_seen_at: dict[CallEdge, Minute] = field(default_factory=dict)
    shared: SharedDependencies = field(default_factory=SharedDependencies)


@dataclass
class AnomalyAction:
    """Actions reference the anomaly, root and independent count as of the end of the step."""

    t: Minute
    kind: AnomalyActionKind
    anomaly: Anomaly
    episode: Episode | None = None
    detail: str = ""
    merged_into: AnomalyKey | None = None
    root: Episode | None = None
    independent_count: int = 1


def _member(
    episode: Episode, promotion: Promotion | None = None, *, routine: bool = False
) -> MemberState:
    """`episode` as it opens: as its detector reported it, or as admission promoted it."""
    if promotion is None:
        return MemberState(
            episode,
            episode.open_ratio,
            episode.start,
            episode.detected_at or episode.start,
            routine=routine,
        )
    return MemberState(
        episode,
        promotion.ratio,
        promotion.unusual_since or episode.start,
        promotion.at,
        escalated=promotion.unusual_since is not None,
        routine=routine,
    )


class Correlator:
    def __init__(
        self,
        footprints: FootprintSource | None = None,
        cfg: CorrelatorConfig | None = None,
        *,
        series: Mapping[SeriesKey, Mapping[Minute, float | None]] | None = None,
        state: CorrelationState | None = None,
    ) -> None:
        self.footprints = footprints
        self.cfg = cfg or CorrelatorConfig()
        self.series = series if series is not None else {}
        self.state = state or CorrelationState()
        self.by_episode = {key: anomaly for anomaly in self.anomalies for key in anomaly.members}
        self._graph: call_graph.CallGraph | None = None
        # Actions of the step in progress, and the independent count they report per anomaly.
        # An anomaly merged away is counted at the merge: the survivor can union member
        # evidence afterwards, and those unions must not count toward the closed anomaly.
        self._emitted: list[AnomalyAction] = []
        self._independent_counts: dict[AnomalyKey, int] = {}

    @property
    def anomalies(self) -> list[Anomaly]:
        return [*self.state.open_anomalies.values(), *self.state.closed_anomalies.values()]

    @property
    def shared(self) -> SharedDependencies:
        return self.state.shared

    @shared.setter
    def shared(self, value: SharedDependencies) -> None:
        self.state.shared = value

    def step(
        self,
        t: Minute,
        actions: Sequence[EpisodeAction],
        promotions: Mapping[EpisodeKey, Promotion] | None = None,
    ) -> list[AnomalyAction]:
        """Consume detector actions in event time, including empty ticks for quiet close.

        `promotions` are admission's promotions of routine episodes, keyed like the "open"
        actions that report them.
        """
        promotions = promotions or {}
        for _, episode in actions:
            self.refresh(episode)
        self._emitted, self._independent_counts = [], {}
        opened: list[MemberState] = []
        new_routine: list[Episode] = []

        # Register routine episodes and collect new opens. Apply updates to existing members
        # first, so this minute's escalations count when the new opens are matched.
        for action, episode in actions:
            key = episode.key
            owner = self.by_episode.get(key)
            if action == "routine" and owner is None:
                self.state.routine[key] = episode
                new_routine.append(episode)
            elif action == "open" and owner is None:
                self.state.routine.pop(key, None)
                opened.append(_member(episode, promotions.get(key)))
            elif owner is not None and action in ("open", "escalate") and owner.closed_at is None:
                member = owner.members[key]
                if member.closed_at is not None:
                    continue
                # An open of an existing member only matters when it promotes routine support.
                if action == "open" and not member.routine:
                    continue
                member.routine = False
                if action == "escalate":
                    if episode.escalations:
                        member.ratio = episode.escalations[-1][1]
                    member.escalated = True
                else:
                    promoted = _member(episode, promotions.get(key))
                    member.ratio, member.escalated = promoted.ratio, promoted.escalated
                    member.onset, member.detected_at = promoted.onset, promoted.detected_at
                owner.last_activity = t
                self._emit(t, owner, "update", episode)
                self._update_anomaly(t, owner)

        # Record closes before opens, so a series that ends and restarts in the same minute
        # continues its anomaly instead of opening another one.
        for action, episode in actions:
            if action not in ("close", "expire"):
                continue
            key = episode.key
            self.state.routine.pop(key, None)
            owner = self.by_episode.get(key)
            if owner is not None and owner.members[key].closed_at is None:
                owner.members[key].closed_at = t
                owner.last_activity = t

        # Footprints only matter when an open has something to link to. Loading them also
        # teaches the call map that the sort below uses.
        if len(opened) > 1 or (opened and self.state.open_anomalies):
            for member in opened:
                self.footprint(member, t)
        # Place causes observed in the same minute before their effects.
        opened.sort(
            key=lambda m: (
                -self._call_graph.call_path_sort_key(m.episode.series_key),
                m.episode.start,
                m.episode.key,
            )
        )
        for member in opened:
            if member.episode.key not in self.by_episode:
                self._on_open(t, member)
        for episode in new_routine:
            if episode.key in self.state.routine:
                self._attach_new_routine(t, episode)

        for anomaly in list(self.state.open_anomalies.values()):
            # Peaks move without escalating (a failure share can't triple past 100%), so
            # re-check urgency every minute, not only on membership changes and escalations.
            if self._update_urgency(anomaly):
                self._emit(t, anomaly, "urgency")
            elif self._promote_slow(t, anomaly):
                self._emit(t, anomaly, "urgency", detail="sustained slowdown")
            if t - anomaly.last_activity >= self.cfg.quiet_period and all(
                m.closed_at is not None for m in anomaly.members.values()
            ):
                anomaly.closed_at = t
                del self.state.open_anomalies[anomaly.id]
                self.state.closed_anomalies[anomaly.id] = anomaly
                self._emit(t, anomaly, "close", detail="all changes ended")

        for emitted in self._emitted:
            anomaly = emitted.anomaly
            if anomaly.id not in self._independent_counts:
                self._independent_counts[anomaly.id] = self.independent_count(anomaly)
            emitted.independent_count = self._independent_counts[anomaly.id]
            emitted.root = anomaly.root
        return self._emitted

    def _emit(
        self,
        t: Minute,
        anomaly: Anomaly,
        kind: AnomalyActionKind,
        episode: Episode | None = None,
        detail: str = "",
        *,
        merged_into: AnomalyKey | None = None,
    ) -> None:
        if merged_into is not None:
            self._independent_counts[anomaly.id] = self.independent_count(anomaly)
        self._emitted.append(AnomalyAction(t, kind, anomaly, episode, detail, merged_into))

    def refresh(self, episode: Episode) -> None:
        """Hold `episode` in place of an earlier snapshot of it."""
        key = episode.key
        if key in self.state.routine:
            self.state.routine[key] = episode
        if (owner := self.by_episode.get(key)) is not None:
            owner.members[key].episode = episode
        for anomaly in self.anomalies:
            if anomaly.root.key == key:
                anomaly.root = episode

    def prune(self, t: Minute) -> None:
        """Discard closed anomalies that can't be continued, and age out stale call paths."""
        routine_by_series = self._routine_by_series()
        for anomaly_id, anomaly in list(self.state.closed_anomalies.items()):
            closed_at = anomaly.closed_at
            if closed_at is None or t - closed_at <= self.cfg.tolerance:
                continue
            if any(
                self._awaits_routine_restart(anomaly, member, routine_by_series)
                for member in anomaly.members.values()
            ):
                continue
            for key in anomaly.members:
                del self.by_episode[key]
            del self.state.closed_anomalies[anomaly_id]
        for edge, seen_at in list(self.state.edge_seen_at.items()):
            if t - seen_at > self.cfg.call_map_retention:
                del self.state.edge_seen_at[edge]
                del self.state.edges[edge]
                self._graph = None

    def prune_members(self, floor: Minute) -> None:
        """Drop completed non-root members that closed before `floor`.

        A continuous anomaly can contain arbitrarily many completed episodes. Keep its root,
        ongoing members and recent context, preserving alias classes of retained members.
        """
        routine_by_series = self._routine_by_series()
        for anomaly in self.anomalies:
            root_key = anomaly.root.key
            # Keep members a pending routine episode would restart: `prune` and
            # `_continued_anomaly` need them to continue the anomaly when that episode opens.
            expired = {
                key
                for key, member in anomaly.members.items()
                if key != root_key
                and member.closed_at is not None
                and member.closed_at < floor
                and not self._awaits_routine_restart(anomaly, member, routine_by_series)
            }
            if not expired:
                continue

            # Retained members must not point to a representative that no longer exists.
            aliases: dict[EpisodeKey, list[EpisodeKey]] = defaultdict(list)
            for key, member in anomaly.members.items():
                if key not in expired:
                    aliases[self.representative(anomaly, member)].append(key)
            for keys in aliases.values():
                representative = min(keys)
                for key in keys:
                    anomaly.members[key].alias_parent = (
                        None if key == representative else representative
                    )

            services = set(anomaly.blast_radius)
            for key in expired:
                del anomaly.members[key]
                if self.by_episode.get(key) is anomaly:
                    del self.by_episode[key]
            # Localization can name peers that are no longer members. Fall back to the
            # retained root without relocalizing (which may query trace evidence).
            if services - set(anomaly.blast_radius):
                anomaly.localization = _localize(anomaly.root.series_key)

    def _routine_by_series(self) -> dict[SeriesKey, list[Episode]]:
        routine_by_series: dict[SeriesKey, list[Episode]] = defaultdict(list)
        for routine in self.state.routine.values():
            routine_by_series[routine.series_key].append(routine)
        return routine_by_series

    def _awaits_routine_restart(
        self,
        anomaly: Anomaly,
        member: MemberState,
        routine_by_series: Mapping[SeriesKey, Sequence[Episode]],
    ) -> bool:
        """Whether a pending routine episode would continue `anomaly` by restarting `member`."""
        return any(
            (anomaly.closed_at is None or routine.start <= anomaly.closed_at)
            and linking.is_restart(routine, member, self.cfg.tolerance)
            for routine in routine_by_series.get(member.episode.series_key, ())
        )

    def drop_projects(
        self, keep: set[int], owners: Mapping[AnomalyKey, int]
    ) -> tuple[dict[AnomalyKey, Anomaly], list[EpisodeKey]]:
        """Retire anomalies touching projects outside `keep` and forget their evidence.

        `owners` maps published anomalies to the project they were published for. Returns the
        retired anomalies and the ongoing in-scope episodes of retired open anomalies, which are
        kept as support only: reopening one as a standalone finding could recreate
        the retired anomaly's ID.
        """
        state = self.state
        retired: dict[AnomalyKey, Anomaly] = {}
        demoted: list[EpisodeKey] = []
        for anomalies in (state.open_anomalies, state.closed_anomalies):
            for anomaly_id, anomaly in list(anomalies.items()):
                root_project = anomaly.root.series_key.project_id
                if (
                    owners.get(anomaly_id, root_project) in keep
                    and root_project in keep
                    and all(key.series_key.project_id in keep for key in anomaly.members)
                ):
                    for member in anomaly.members.values():
                        if member.footprint is not None:
                            _scope_footprint(member.footprint, keep)
                    continue
                retired[anomaly_id] = anomaly
                del anomalies[anomaly_id]
                for key, member in anomaly.members.items():
                    if self.by_episode.get(key) is not anomaly:
                        continue
                    del self.by_episode[key]
                    if (
                        anomaly.closed_at is None
                        and member.closed_at is None
                        and member.episode.ended_at is None
                        and member.episode.change_type != ChangeType.NEW_FAILURE_MODE
                        and key.series_key.project_id in keep
                    ):
                        state.routine[key] = member.episode
                        demoted.append(key)
        for key in [key for key in state.routine if key.series_key.project_id not in keep]:
            del state.routine[key]
        for edge in list(state.edges):
            if edge.caller.project_id not in keep or edge.callee.project_id not in keep:
                del state.edges[edge]
                state.edge_seen_at.pop(edge, None)
                self._graph = None
        state.shared.drop_projects(keep)
        return retired, demoted

    def _on_open(self, t: Minute, member: MemberState) -> None:
        episode = member.episode
        candidates = []
        for anomaly in self.state.open_anomalies.values():
            links = [
                link
                for existing in self._live_members(t, anomaly, episode)
                if (link := linking.link(self, t, member, existing)) is not None
            ]
            if links:
                candidates.append((anomaly, min(links, key=lambda link: link.rank(episode)), links))

        if candidates:
            candidates.sort(key=lambda item: item[1].rank(episode))
            anomaly, best, links = candidates[0]
            self._add_member(anomaly, member)
            self._record_aliases(anomaly, member, links)
            self._emit(t, anomaly, "join", episode, best.detail)
            for other, link, other_links in candidates[1:]:
                if linking.also_merges(member, best, link, self.cfg.timing_only_onset_gap) or any(
                    identity.bridges_anomalies for identity in other_links
                ):
                    self._merge(t, anomaly, other)
                    self._record_aliases(anomaly, member, other_links)
        elif continuation := self._continued_anomaly(member):
            anomaly, previous = continuation
            anomaly.closed_at = None
            self.state.open_anomalies[anomaly.id] = self.state.closed_anomalies.pop(anomaly.id)
            self._add_member(anomaly, member)
            self._union(anomaly, member, previous)
            self._emit(t, anomaly, "reopen", episode, "same series restarted")
        elif home := self._failure_mode_home(t, episode):
            anomaly = home
            self._add_member(anomaly, member)
            self._emit(t, anomaly, "join", episode, "new failure mode in an affected service")
        else:
            anomaly = self._create_anomaly(t, member)
            if same_issue := self._anomaly_with_same_issue(t, anomaly):
                # The new anomaly was never reported, so it merges silently.
                self._merge(t, same_issue, anomaly, announced=False)
                anomaly = same_issue
                self._emit(t, anomaly, "join", episode, "same driving issue")
            else:
                self._emit(t, anomaly, "open", episode)

        self._attach_routine_causes(t, anomaly, member)
        anomaly.last_activity = t
        self._update_anomaly(t, anomaly)

    def _live_members(
        self, t: Minute, anomaly: Anomaly, episode: Episode | None = None
    ) -> Iterable[MemberState]:
        for member in anomaly.members.values():
            if member.closed_at is None or t - member.closed_at <= self.cfg.closed_member_grace:
                yield member
            elif episode is not None and linking.is_restart(episode, member, self.cfg.tolerance):
                yield member

    def _create_anomaly(self, t: Minute, member: MemberState) -> Anomaly:
        episode = member.episode
        anomaly = Anomaly(
            id=_anomaly_id(episode),
            opened_at=t,
            root=episode,
            last_activity=t,
            localization=_localize(episode.series_key),
        )
        self.state.open_anomalies[anomaly.id] = anomaly
        self._add_member(anomaly, member)
        return anomaly

    def _add_member(self, anomaly: Anomaly, member: MemberState) -> None:
        key = member.episode.key
        anomaly.members[key] = member
        self.by_episode[key] = anomaly

    def _merge(self, t: Minute, into: Anomaly, other: Anomaly, *, announced: bool = True) -> None:
        """Move `other`'s members into `into`. Unless `other` is `announced`, the caller
        reports the merge."""
        for member in other.members.values():
            self._add_member(into, member)
        into.opened_at = min(into.opened_at, other.opened_at)
        if other.urgency.rank > into.urgency.rank:
            into.urgency = other.urgency
        del self.state.open_anomalies[other.id]
        other.closed_at = t
        if announced:
            self._emit(t, into, "join", detail="merged structurally linked anomalies")
            self._emit(t, other, "close", detail="merged into another anomaly", merged_into=into.id)

    def _continued_anomaly(self, member: MemberState) -> tuple[Anomaly, MemberState] | None:
        for anomaly in reversed(self.state.closed_anomalies.values()):
            if anomaly.closed_at is not None and anomaly.closed_at >= member.episode.start:
                for previous in anomaly.members.values():
                    if linking.is_restart(member.episode, previous, self.cfg.tolerance):
                        return anomaly, previous
        return None

    def _failure_mode_home(self, t: Minute, episode: Episode) -> Anomaly | None:
        if episode.change_type != ChangeType.NEW_FAILURE_MODE:
            return None
        service = service_of(episode.series_key)
        for anomaly in self.state.open_anomalies.values():
            if any(
                service_of(member.episode.series_key) == service
                and (
                    abs(member.episode.start - episode.start) <= self.cfg.tolerance
                    or linking.worsened_near(member, episode.start, self.cfg.tolerance, t)
                )
                for member in self._live_members(t, anomaly)
            ):
                return anomaly
        return None

    def _anomaly_with_same_issue(self, t: Minute, anomaly: Anomaly) -> Anomaly | None:
        issue_keys = {
            (episode.series_key.project_id, issue)
            for episode in anomaly.episodes
            for issue in episode.issue_ids
        }
        if not issue_keys:
            return None
        for other in self.state.open_anomalies.values():
            if (
                other is not anomaly
                and t - other.opened_at <= self.cfg.tolerance
                and any(
                    (episode.series_key.project_id, issue) in issue_keys
                    for episode in other.episodes
                    for issue in episode.issue_ids
                )
            ):
                return other
        return None

    def _attach_routine_causes(self, t: Minute, anomaly: Anomaly, source: MemberState) -> None:
        for routine in list(self.state.routine.values()):
            support = self._attach_routine(t, anomaly, source, routine)
            if support is not None:
                self._bridge_support(t, anomaly, support)

    def _attach_new_routine(self, t: Minute, routine: Episode) -> None:
        for anomaly in self.state.open_anomalies.values():
            for source in self._live_members(t, anomaly):
                support = self._attach_routine(t, anomaly, source, routine)
                if support is None:
                    continue
                self._bridge_support(t, anomaly, support)
                anomaly.last_activity = t
                self._update_anomaly(t, anomaly)
                return

    def _attach_routine(
        self, t: Minute, anomaly: Anomaly, source: MemberState, routine: Episode
    ) -> MemberState | None:
        """Attach `routine` as support for `source`, whichever of the two arrived first."""
        support = self._attach_shared_support(t, anomaly, source, routine)
        if support is not None or source.routine:
            return support
        # A restart stays pending: if it opens, it continues the anomaly as the same series.
        if (
            routine.series_key == source.episode.series_key
            and linking.overlaps(source.episode, routine, self.cfg.tolerance)
            and not linking.is_restart(routine, source, self.cfg.tolerance)
        ):
            return self._attach_support(t, anomaly, routine, "same series", alias_of=source)
        return self._attach_downstream_support(t, anomaly, source, routine)

    def _attach_shared_support(
        self, t: Minute, anomaly: Anomaly, source: MemberState, routine: Episode
    ) -> MemberState | None:
        if self.shared.evidence_for(routine.series_key, source.episode.series_key) is None:
            return None
        support = _member(routine, routine=True)
        link = linking.link(self, t, support, source)
        if link is None or link.kind != "shared":
            return None
        return self._attach_support(t, anomaly, routine, link.detail, alias_of=source)

    def _attach_downstream_support(
        self, t: Minute, anomaly: Anomaly, source: MemberState, routine: Episode
    ) -> MemberState | None:
        if not linking.is_downstream_support(self, t, source, routine):
            return None
        return self._attach_support(
            t, anomaly, routine, "downstream routine change seen in affected traces"
        )

    def _attach_support(
        self,
        t: Minute,
        anomaly: Anomaly,
        episode: Episode,
        detail: str,
        *,
        alias_of: MemberState | None = None,
    ) -> MemberState:
        member = _member(episode, routine=True)
        self._add_member(anomaly, member)
        if alias_of is not None:
            self._union(anomaly, member, alias_of)
        self.state.routine.pop(episode.key, None)
        self._emit(t, anomaly, "join", episode, detail)
        return member

    def _bridge_support(self, t: Minute, anomaly: Anomaly, support: MemberState) -> None:
        """Merge other open anomalies that `support` also supports.

        A routine episode attaches to the first anomaly it supports, so merge the others it
        links to as one piece of evidence or explains as their downstream change. Otherwise
        the grouping would depend on which anomaly it found first.
        """
        for other in list(self.state.open_anomalies.values()):
            if other is anomaly:
                continue
            members = list(self._live_members(t, other))
            links = [
                link
                for member in members
                if (link := linking.link(self, t, support, member)) is not None
                and link.bridges_anomalies
            ]
            if links or any(
                not member.routine
                and linking.is_downstream_support(self, t, member, support.episode)
                for member in members
            ):
                self._merge(t, anomaly, other)
                self._record_aliases(anomaly, support, links)

    def _record_aliases(
        self, anomaly: Anomaly, member: MemberState, links: Iterable[linking.Link]
    ) -> None:
        for link in links:
            if link.same_evidence:
                self._union(anomaly, member, link.member)

    @staticmethod
    def representative(anomaly: Anomaly, member: MemberState) -> EpisodeKey:
        """The member's alias-class representative (union-find with path compression)."""
        key = member.episode.key
        path = []
        while (parent := anomaly.members[key].alias_parent) is not None:
            path.append(key)
            key = parent
        for child in path:
            anomaly.members[child].alias_parent = key
        return key

    def _union(self, anomaly: Anomaly, a: MemberState, b: MemberState) -> None:
        left, right = self.representative(anomaly, a), self.representative(anomaly, b)
        if left != right:
            anomaly.members[max(left, right)].alias_parent = min(left, right)

    def independent_count(self, anomaly: Anomaly) -> int:
        """Number of alias classes among non-routine members."""
        return len(
            {self.representative(anomaly, m) for m in anomaly.members.values() if not m.routine}
        )

    def _update_anomaly(self, t: Minute, anomaly: Anomaly) -> None:
        if self._localize_anomaly(t, anomaly):
            self._emit(t, anomaly, "localize", anomaly.root)
        if self._update_urgency(anomaly):
            self._emit(t, anomaly, "urgency")

    def _localize_anomaly(self, t: Minute, anomaly: Anomaly) -> bool:
        """Re-root `anomaly` at the member most likely to be the cause.

        Skip upstream symptoms of other members, keep the widest shared-dependency coverage,
        then pick the largest, most downstream and most specific change among the earliest.
        """
        members = list(anomaly.members.values())
        if len(members) < 2:
            return False

        def is_upstream_symptom(member: MemberState) -> bool:
            key = member.episode.series_key
            footprint = self.footprint(member, t)
            for other in members:
                if other is member:
                    continue
                other_key = other.episode.series_key
                related = service_of(key) == service_of(other_key) or (
                    footprint is not None and footprint.touches(other_key, self.cfg.min_trace_share)
                )
                # Ordering may build a call graph, so only order related pairs.
                if (
                    related
                    and self.direction(key, other_key, (footprint, other.footprint))
                    == CallDirection.DOWNSTREAM
                ):
                    return True
            return False

        def shared_coverage(member: MemberState) -> int:
            return len(
                {
                    service_of(other.episode.series_key)
                    for other in members
                    if self.shared.evidence_for(member.episode.series_key, other.episode.series_key)
                }
            )

        candidates = [m for m in members if not is_upstream_symptom(m)] or members
        coverage = [(m, shared_coverage(m)) for m in candidates]
        best_coverage = max(c for _, c in coverage)
        candidates = [m for m, c in coverage if c == best_coverage]
        earliest = min(m.episode.start for m in candidates)
        best = max(
            (m for m in candidates if m.episode.start <= earliest + self.cfg.tolerance),
            key=lambda m: (
                size_of(m.ratio),
                self._call_graph.call_path_sort_key(m.episode.series_key),
                not is_service_wide(m.episode.series_key),
            ),
        )
        key = best.episode.series_key
        localization = _localize(key)
        shared = sorted(
            {
                service_of(m.episode.series_key)
                for m in members
                if self.shared.evidence_for(key, m.episode.series_key)
            }
        )
        if shared:
            localization += f" (shared with {', '.join(map(str, shared))})"
        if waiting := _waiting_on(key, best.footprint):
            localization += f", waiting on {waiting}"
        if best.episode.key == anomaly.root.key and localization == anomaly.localization:
            return False
        anomaly.root = best.episode
        anomaly.localization = localization
        return True

    def _update_urgency(self, anomaly: Anomaly) -> bool:
        members = [m for m in anomaly.members.values() if not m.routine]
        new = urgency(members, self.cfg.high_urgency_users)
        if new.rank > anomaly.urgency.rank:
            anomaly.urgency = new
            return True
        return False

    def _promote_slow(self, t: Minute, anomaly: Anomaly) -> bool:
        ratio = self.cfg.slow_promote_ratio
        if ratio is None or anomaly.urgency != Urgency.LOW:
            return False
        for member in anomaly.members.values():
            episode = member.episode
            if (
                not member.routine
                and member.closed_at is None
                and episode.change_type == ChangeType.SLOWDOWN
                and episode.sustained_at is not None
                and episode.sustained_at <= t
                and t - episode.start >= self.cfg.slow_promote_after
                and (episode.recent_ratio is None or episode.recent_ratio >= ratio)
            ):
                anomaly.urgency = Urgency.MEDIUM
                return True
        return False

    def footprint(self, member: MemberState, observation_minute: Minute) -> TraceFootprint | None:
        """The member's trace footprint, loaded once; also learns the call map from it."""
        if self.footprints is not None and not member.footprint_loaded:
            footprint = self.footprints.footprint(
                member.episode, member.detected_at, observation_minute + timedelta(minutes=1)
            )
            if footprint is FOOTPRINT_DEFERRED:
                return None
            member.footprint = footprint
            member.footprint_loaded = True
            if member.footprint:
                for edge, count in member.footprint.edges.items():
                    if count <= 0 or edge.caller == edge.callee:
                        continue
                    last_seen = self.state.edge_seen_at.get(edge, observation_minute)
                    if observation_minute - last_seen > self.cfg.call_map_retention:
                        self.state.edges[edge] = count
                    else:
                        self.state.edges[edge] += count
                    self.state.edge_seen_at[edge] = observation_minute
                    self._graph = None
        return member.footprint

    @property
    def _call_graph(self) -> call_graph.CallGraph:
        if self._graph is None:
            self._graph = call_graph.CallGraph(self.state.edges, majority_direction_only=True)
        return self._graph

    def direction(
        self,
        from_key: SeriesKey,
        to_key: SeriesKey,
        footprints: Sequence[TraceFootprint | None] = (),
    ) -> CallDirection | None:
        # Prefer direction observed in the affected traces to the historical call map.
        direction = call_graph.observed_direction(from_key, to_key, footprints)
        if direction is not None:
            return direction
        return self._call_graph.direction(from_key, to_key)


def urgency(members: Sequence[MemberState], high_urgency_users: float) -> Urgency:
    """Classify the anomaly from observed failure, affected-user and escalation evidence."""
    failing = [member for member in members if _is_failing(member.episode)]
    if any(
        member.escalated or _gained_many_users(member.episode, high_urgency_users)
        for member in failing
    ):
        return Urgency.HIGH
    if (
        failing
        or any(member.escalated for member in members)
        or len({member.episode.series_key.project_id for member in members}) > 1
    ):
        return Urgency.MEDIUM
    return Urgency.LOW


def _observed_increase(episode: Episode) -> float:
    # Detectors keep an episode's `actual` and `expected` at its peak. Its ratios include a
    # detector prior, so they can't recover the observed level.
    return episode.actual - episode.expected


def _is_failing(episode: Episode) -> bool:
    key = episode.series_key
    if key.signal in ERROR_SIGNALS:
        return True
    return (
        key.metric == Metric.FAILURE_RATE and _observed_increase(episode) >= FAILING_RATE_INCREASE
    )


def _gained_many_users(episode: Episode, high_urgency_users: float) -> bool:
    return (
        episode.series_key.metric == Metric.COUNT_UNIQUE_USER
        and _observed_increase(episode) >= high_urgency_users
    )


def _anomaly_id(episode: Episode) -> AnomalyKey:
    key = episode.series_key
    # The ID must stay stable for open anomalies across deploys and checkpoint format
    # changes. Keep hashing the project as a string.
    identity = (
        str(key.project_id),
        key.env,
        key.signal,
        key.metric,
        key.dim_value,
        episode.change_type,
        episode.start.isoformat(),
    )
    return AnomalyKey(hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:32])


_SLICE_NOUNS = {
    Signal.ENDPOINTS: "endpoint",
    Signal.OUTBOUND_DB: "database",
    Signal.OUTBOUND_HTTP: "dependency",
}
_TOTAL_NOUNS = {
    (Signal.ERROR_RATE, Metric.ERRORS_PER_REQUEST): "error rate",
    (Signal.FAILED_RATE, Metric.FAILED_PER_REQUEST): "failed-request rate",
    (Signal.ERRORS, Metric.COUNT_UNIQUE_USER): "affected users",
    (Signal.ERRORS, Metric.COUNT): "errors",
    (Signal.REQUESTS, Metric.COUNT): "traffic",
}


def _localize(key: SeriesKey) -> str:
    if not is_service_wide(key):
        return f"{service_of(key)} {_SLICE_NOUNS[key.signal]} {mask_dim(key.dim_value)}"
    if key.signal == Signal.NEW_ISSUE:
        return f"{service_of(key)} new issue {key.dim_value}"
    noun = _TOTAL_NOUNS.get((key.signal, key.metric), key.signal)
    return f"{service_of(key)} {noun} (service-wide)"


def _scope_footprint(footprint: TraceFootprint, keep: set[int]) -> None:
    """Forget trace evidence about services of projects outside `keep`."""
    for part in [part for part in footprint.slices if part.service.project_id not in keep]:
        del footprint.slices[part]
    for edge in list(footprint.edges):
        if edge.caller.project_id not in keep or edge.callee.project_id not in keep:
            del footprint.edges[edge]


# An endpoint waits on a dependency of its service that appears in at least half of its
# affected traces and takes most of the endpoint's own p95.
_MIN_WAIT_TRACE_SHARE = 0.5
_MIN_WAIT_SHARE_OF_ENDPOINT_P95 = 0.6


def _waiting_on(key: SeriesKey, footprint: TraceFootprint | None) -> str | None:
    if key.signal != Signal.ENDPOINTS or footprint is None:
        return None
    own = footprint.slices.get(service_slice_of(key))
    if own is None or not own.p95_ms:
        return None
    waits = [
        (stats.p95_ms, part.signal, part.dim_value)
        for part, stats in footprint.slices.items()
        if part.service == service_of(key)
        and part.signal in DEPENDENCY_SIGNALS
        and stats.trace_share >= _MIN_WAIT_TRACE_SHARE
        and stats.p95_ms is not None
        and stats.p95_ms >= _MIN_WAIT_SHARE_OF_ENDPOINT_P95 * own.p95_ms
    ]
    if not waits:
        return None
    duration_ms, signal, dimension = max(waits)
    label = "database" if signal == Signal.OUTBOUND_DB else "calls to"
    return (
        f"{label} {mask_dim(dimension)}"
        f" (p95 {_format_seconds(duration_ms)} of {_format_seconds(own.p95_ms)})"
    )


def _format_seconds(milliseconds: float) -> str:
    return f"{milliseconds / 1000:.1f}s"
