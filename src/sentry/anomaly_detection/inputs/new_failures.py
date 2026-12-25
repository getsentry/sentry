"""Discover new error issues by their distinct-user threshold crossings.

Users are observed by Snuba receive time, not client event time: a user counts
from the minute Sentry received their first event for the issue. A late or
buffered event is therefore observed by the run that covers its arrival rather
than backdated into an interval that was already published. As long as Snuba
holds every event received before a run's end (the scheduler waits out an
ingest delay before closing a minute), runs over adjacent intervals agree on
every past observation and report each crossing exactly once.

Issues are anchored the same way. A group's onset is when Sentry received its
first event and its title is that event's title. Later events cannot change
either, unlike Group.first_seen, which moves back for a late event, or
Group.title, which follows the latest event. So every run agrees on each
group's title lifetime, lead, and episode key. A regressed group starts a new
episode, anchored on the first event received for it since the regression.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, NamedTuple

from django.db.models import F
from sentry_sdk import traces
from snuba_sdk import (
    And,
    BooleanCondition,
    Column,
    Condition,
    Direction,
    Entity,
    Function,
    Limit,
    Offset,
    Op,
    Or,
    OrderBy,
    Query,
)

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    Metric,
    SeriesKey,
    Service,
    Signal,
    as_minute,
)
from sentry.anomaly_detection.frame import MAX_ENVIRONMENTS
from sentry.anomaly_detection.inputs.measurements import ERROR_USER
from sentry.anomaly_detection.inputs.query import (
    error_env,
    error_where,
    number,
    project_map,
    run_errors,
    utc,
)
from sentry.anomaly_detection.inputs.shapes import DAY, DailyShapes, day_of
from sentry.grouping.grouptype import ErrorGroupType
from sentry.models.group import Group, GroupStatus
from sentry.snuba.referrer import Referrer
from sentry.types.group import GroupSubStatus
from sentry.utils import metrics

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project
    from sentry.search.events.types import SnubaRow

_REFERRER = Referrer.ANOMALY_DETECTION_ENRICH.value
_ISSUE_LIFETIME = timedelta(hours=1)
# A group starts a title's lifetime only if no group with that title was first
# received in the lifetime before it. Lifetimes that can still cross start after
# (start - lifetime), so deciding them needs one more lifetime of history.
_GROUP_LOOKBACK = 2 * _ISSUE_LIFETIME
# How long before its group's onset an error may have happened and still count.
# Errors reported later, such as a crash sent on a much later app launch or one
# from a device with a wrong clock, are not counted, and a group whose own first
# error is that late is not new. Every run applies the same bound, so runs agree.
_MAX_REPORT_DELAY = timedelta(hours=1)
# Relay replaces event timestamps further than this ahead of receive time.
_MAX_FUTURE_SKEW = timedelta(minutes=1)
_MINUTE = timedelta(minutes=1)
_MAX_NEW_GROUPS = 500  # Highest-volume candidate groups per project.
# Snuba alone cannot tell an old group that was quiet before the scan from a new
# one, so discovery keeps headroom for the groups the onset check then drops.
_MAX_DISCOVERED_GROUPS = 4 * _MAX_NEW_GROUPS
# Most recently seen regressed groups per project. Each adds a condition to the
# query that finds their onsets.
_MAX_REGRESSED_GROUPS = 100
# Crossing query pages per run, spent on the titles with the most estimated
# users first. Only titles that received a user in the interval, or whose
# threshold falls at midnight, can cross in it and spend pages. A title that
# does not fit is not evaluated for this interval, and a crossing it made in
# the interval is not reported: later runs only report crossings in their own
# interval.
_MAX_ISSUE_QUERIES = 50
_ISSUE_USER_PAGE_SIZE = 10_000  # SnQL limits each page to 10,000 rows.
_MIN_NEW_USERS = 10
# Share of a service's median hourly users that a new failure must reach.
_MEDIAN_USER_SHARE = 0.05


def _minute_floor(timestamp: datetime) -> datetime:
    return timestamp.replace(second=0, microsecond=0)


def _observed_at(timestamp: datetime) -> datetime:
    return _minute_floor(timestamp) + _MINUTE


class NewFailureThresholds:
    """Scale each service's threshold by its median hourly users before the day."""

    def __init__(self, users: Mapping[datetime, Mapping[Service, float]]) -> None:
        self._users = users  # Median hourly users by day, see inputs.shapes.

    def at(self, scope: Service, observation_end: datetime) -> float:
        """The threshold of an observation, from hours closed before its day began."""
        users = self._users.get(day_of(utc(observation_end)), {}).get(scope, 0.0)
        return max(float(_MIN_NEW_USERS), _MEDIAN_USER_SHARE * users)

    def falling_scopes(self, start: datetime, end: datetime) -> Iterator[Service]:
        """Find environments where existing users can cross without a new error."""
        boundary = day_of(utc(start)) + DAY
        while boundary <= end:
            scopes = {*self._users.get(boundary - DAY, {}), *self._users.get(boundary, {})}
            for scope in sorted(scopes):
                if math.ceil(self.at(scope, boundary)) < math.ceil(
                    self.at(scope, boundary - _MINUTE)
                ):
                    yield scope
            boundary += DAY


class ThresholdWindow(NamedTuple):
    start: datetime
    end: datetime
    threshold: float


@dataclass(frozen=True)
class FailureScope:
    project: Project
    environment: str
    start: datetime
    end: datetime
    thresholds: NewFailureThresholds | Mapping[Service, float]

    def threshold_windows(self, start: datetime, end: datetime) -> Iterator[ThresholdWindow]:
        key = Service(self.project.id, self.environment)
        if not isinstance(self.thresholds, NewFailureThresholds):
            threshold = self.thresholds.get(key, float(_MIN_NEW_USERS))
            if not math.isfinite(threshold) or threshold <= 0:
                threshold = float(_MIN_NEW_USERS)
            yield ThresholdWindow(start, end, threshold)
            return

        while start < end:
            stop = min(day_of(start) + DAY, end)
            yield ThresholdWindow(start, stop, self.thresholds.at(key, start))
            start = stop


class NewGroup(NamedTuple):
    """An error group, described by the first event received for its episode."""

    id: int
    title: str
    onset: datetime  # When Sentry received the episode's first event.
    regressed: bool  # The episode began when the group regressed.


class TitleWindow(NamedTuple):
    """One lifetime of an issue title: its groups ordered by onset."""

    title: str
    groups: tuple[NewGroup, ...]

    @property
    def lead(self) -> NewGroup:
        return self.groups[0]

    @property
    def onset(self) -> datetime:
        return self.lead.onset

    @property
    def earliest_event(self) -> datetime:
        """Errors that happened before this are not counted, see _MAX_REPORT_DELAY."""
        return _minute_floor(self.onset - _MAX_REPORT_DELAY)


class TitleCandidate(NamedTuple):
    scope: FailureScope
    window: TitleWindow
    members: tuple[NewGroup, ...]  # Window groups with errors in the scope's environment.
    estimated_users: float
    event_count: float
    # Distinct users received in the scope's interval, summed over members. A
    # title without any can cross only if its threshold falls at midnight.
    interval_users: float
    # Distinct users first received before the scope's start, from the member
    # with the most: a lower bound on the title's audience at that point.
    prior_users: float


class IssueCrossing(NamedTuple):
    detected_at: datetime
    threshold: float
    users: int


def new_failure_thresholds(shapes: DailyShapes) -> NewFailureThresholds:
    return NewFailureThresholds(shapes.users)


@traces.trace
def collect_new_failure_modes(
    organization: Organization,
    projects: Sequence[Project],
    thresholds: NewFailureThresholds | Mapping[Service, float],
    start: datetime,
    end: datetime,
) -> list[Episode]:
    """Find issue milestones observable at minute closes in (start, end]."""
    projects_by_id = project_map(organization, projects)
    start, end = utc(start), utc(end)
    if start >= end:
        return []

    boundary_environments: dict[int, set[str]] = defaultdict(set)
    if isinstance(thresholds, NewFailureThresholds):
        for project_id, environment in thresholds.falling_scopes(start, end):
            boundary_environments[project_id].add(environment)
    candidates: list[TitleCandidate] = []
    for project_id, project in projects_by_id.items():
        windows = [
            window
            for window in _title_windows(_new_groups(organization, project, start, end))
            if window.onset + _ISSUE_LIFETIME > start
        ]
        if not windows:
            continue
        environments = set(_received_environments(organization, project, windows, start, end))
        # Scopes whose threshold falls at midnight supplement received errors;
        # a quiet scope's threshold change cannot displace an active scope.
        falling = boundary_environments.get(project_id, ())
        environments.update(falling)
        if environments:
            candidates.extend(
                candidate
                for candidate in _title_candidates(
                    organization, project, sorted(environments), windows, thresholds, start, end
                )
                # A title that received no user in the interval cannot cross in
                # it, so it must not spend pages a crossing title needs.
                if candidate.interval_users or candidate.scope.environment in falling
            )

    candidates.sort(
        key=lambda candidate: (
            -candidate.estimated_users,
            candidate.scope.project.id,
            candidate.scope.environment,
            candidate.window.lead.id,
        )
    )
    new_episodes: list[Episode] = []
    pages_left = _MAX_ISSUE_QUERIES
    unevaluated = 0
    for candidate in candidates:
        threshold_windows = _replay_windows(candidate)
        if threshold_windows is None:
            continue
        users_needed = math.ceil(max(window.threshold for window in threshold_windows))
        pages = math.ceil(users_needed / _ISSUE_USER_PAGE_SIZE)
        if pages > pages_left:
            unevaluated += 1
            continue
        pages_left -= pages
        new_episodes.extend(
            _collect_title_crossings(organization, candidate, threshold_windows, users_needed)
        )
    if unevaluated:
        metrics.incr(
            "anomaly_detection.new_failures.query_budget_exhausted",
            amount=unevaluated,
            sample_rate=1.0,
        )
    return sorted(
        new_episodes, key=lambda episode: (episode.detected_at or episode.start, episode.series_key)
    )


def _window_conditions(
    project: Project, windows: Sequence[TitleWindow], end: datetime
) -> list[Condition | BooleanCondition]:
    """Scope errors to the windows' groups, as received before end."""
    return [
        # Counted errors happen no earlier than their window allows, and Relay
        # bounds how far an event's timestamp can lead its receipt.
        *error_where(
            project,
            min(window.earliest_event for window in windows),
            end + _MAX_FUTURE_SKEW,
        ),
        Condition(Column("received"), Op.LT, end),
        *_group_conditions(group for window in windows for group in window.groups),
    ]


def _group_conditions(groups: Iterable[NewGroup]) -> list[Condition | BooleanCondition]:
    """Scope errors to the groups' episodes.

    A new group's errors are all received at or after its onset, but a regressed
    group also has errors from before its regression, which are not counted.
    """
    members = list(groups)
    conditions: list[Condition | BooleanCondition] = [
        Condition(Column("group_id"), Op.IN, [group.id for group in members])
    ]
    regressed = [group for group in members if group.regressed]
    if not regressed:
        return conditions
    episodes: list[Condition | BooleanCondition] = [
        And(
            [
                Condition(Column("group_id"), Op.EQ, group.id),
                Condition(Column("received"), Op.GTE, group.onset),
            ]
        )
        for group in regressed
    ]
    new_ids = [group.id for group in members if not group.regressed]
    if new_ids:
        episodes.append(Condition(Column("group_id"), Op.IN, new_ids))
    conditions.append(_any_of(episodes))
    return conditions


def _any_of(conditions: Sequence[Condition | BooleanCondition]) -> Condition | BooleanCondition:
    # Or requires at least two conditions.
    return conditions[0] if len(conditions) == 1 else Or(conditions)


def _received_environments(
    organization: Organization,
    project: Project,
    windows: Sequence[TitleWindow],
    start: datetime,
    end: datetime,
) -> list[str]:
    """Rank environments by the windows' errors received in [start, end).

    A crossing needs a user received in the interval. Rank by receive time, not
    event time: a late event's timestamp can precede the interval.
    """
    count = Function("count", [])
    rows = run_errors(
        organization,
        Query(
            match=Entity("events"),
            select=[count],
            groupby=[error_env("env")],
            where=[
                *_window_conditions(project, windows, end),
                Condition(Column("received"), Op.GTE, start),
            ],
            # Keep the busiest environments, so short-lived preview environments
            # cannot displace production.
            orderby=[OrderBy(count, Direction.DESC), OrderBy(Column("env"), Direction.ASC)],
            limit=Limit(MAX_ENVIRONMENTS),
        ),
        _REFERRER,
    )
    return [row["env"] for row in rows]


def _first_event_columns() -> tuple[Function, Function, Function]:
    """Select each group's onset, event count, and the title of its first event."""
    return (
        Function("min", [Column("received")], "onset"),
        Function("count", [], "events"),
        Function(
            "argMin",
            [Column("title"), Function("tuple", [Column("received"), Column("event_id")])],
            "first_title",
        ),
    )


def _new_groups(
    organization: Organization, project: Project, start: datetime, end: datetime
) -> list[NewGroup]:
    """Find error groups first received, or regressed, in [start - lookback, end).

    Groups are ordered busiest first.
    """
    lookback_start = start - _GROUP_LOOKBACK
    onset, events, first_title = _first_event_columns()
    rows = run_errors(
        organization,
        Query(
            match=Entity("events"),
            select=[onset, events, first_title],
            groupby=[Column("group_id")],
            where=[
                *error_where(project, lookback_start - _MAX_REPORT_DELAY, end + _MAX_FUTURE_SKEW),
                Condition(Column("received"), Op.LT, end),
            ],
            # A group with an error received before the lookback is not new.
            having=[Condition(onset, Op.GTE, lookback_start)],
            orderby=[OrderBy(events, Direction.DESC), OrderBy(Column("group_id"), Direction.ASC)],
            limit=Limit(_MAX_DISCOVERED_GROUPS),
        ),
        _REFERRER,
    )
    regressions = _regressions(project, lookback_start)
    # The scan holds a group's first event only if it happened within the report
    # delay of its receipt. active_at keeps that event's time, and late events do
    # not move it as they move first_seen, so it also rules out old groups that
    # were quiet before the scan. A regressed group's errors from before its
    # regression can sit in the scan, so its onset comes from _regressed_rows.
    active_at = dict(
        Group.objects.filter(
            project_id=project.id,
            id__in=[row["group_id"] for row in rows if row["group_id"] not in regressions],
            type=ErrorGroupType.type_id,
        ).values_list("id", "active_at")
    )
    found = [
        *_episode_groups(rows, active_at, regressed=False),
        *_episode_groups(
            _regressed_rows(organization, project, regressions, lookback_start, end),
            regressions,
            regressed=True,
        ),
    ]
    found.sort(key=lambda item: (-item[0], item[1].id))
    if (
        len(rows) == _MAX_DISCOVERED_GROUPS
        or len(regressions) == _MAX_REGRESSED_GROUPS
        or len(found) > _MAX_NEW_GROUPS
    ):
        # Prefer volume, so a burst of one-event groups cannot crowd out an incident.
        metrics.incr("anomaly_detection.new_failures.group_limit", sample_rate=1.0)
    return [group for _, group in found[:_MAX_NEW_GROUPS]]


def _episode_groups(
    rows: Iterable[SnubaRow], first_events: Mapping[int, datetime | None], *, regressed: bool
) -> Iterator[tuple[float, NewGroup]]:
    """Keep groups whose first event happened within the report delay of their onset."""
    for row in rows:
        first_event = first_events.get(row["group_id"])
        onset = utc(row["onset"])
        if first_event is not None and utc(first_event) >= onset - _MAX_REPORT_DELAY:
            yield row["events"], NewGroup(row["group_id"], row["first_title"], onset, regressed)


def _regressions(project: Project, lookback_start: datetime) -> dict[int, datetime]:
    """Map the error groups that regressed within the lookback to their active_at."""
    earliest = lookback_start - _MAX_REPORT_DELAY
    regressions = (
        Group.objects.filter(
            project_id=project.id,
            status=GroupStatus.UNRESOLVED,
            # A regression that escalates is still the same episode.
            substatus__in=(GroupSubStatus.REGRESSED, GroupSubStatus.ESCALATING),
            type=ErrorGroupType.type_id,
            last_seen__gte=earliest,
            active_at__gte=earliest,
            # A group resolved and back within the report delay of its first
            # event continues the episode it started as a new group.
            first_seen__lt=F("active_at") - _MAX_REPORT_DELAY,
        )
        .order_by("-last_seen", "id")
        .values_list("id", "active_at")[:_MAX_REGRESSED_GROUPS]
    )
    return {group_id: active_at for group_id, active_at in regressions if active_at is not None}


def _regressed_rows(
    organization: Organization,
    project: Project,
    regressions: Mapping[int, datetime],
    lookback_start: datetime,
    end: datetime,
) -> list[SnubaRow]:
    """Describe regressed groups by the events received for them since they regressed.

    A regression sets active_at to the later of the regressing event's time and
    the group's last event before it, so only the new episode's events are
    stamped at or after it. A late event stamped before it is not counted, as a
    new group's late events are not.
    """
    if not regressions:
        return []
    # Snuba stores event timestamps to the second.
    since = {group_id: utc(at).replace(microsecond=0) for group_id, at in regressions.items()}
    scan_start, scan_end = min(since.values()), end + _MAX_FUTURE_SKEW
    if scan_start >= scan_end:
        # A run ends minutes behind the clock, so every group here regressed
        # after the last event time it scans. No scanned event can start their
        # episodes, and Snuba rejects a time range that starts after it ends.
        return []
    episodes = [
        And(
            [
                Condition(Column("group_id"), Op.EQ, group_id),
                Condition(Column("timestamp"), Op.GTE, at),
            ]
        )
        for group_id, at in sorted(since.items())
    ]
    onset, events, first_title = _first_event_columns()
    return run_errors(
        organization,
        Query(
            match=Entity("events"),
            select=[onset, events, first_title],
            groupby=[Column("group_id")],
            where=[
                *error_where(project, scan_start, scan_end),
                Condition(Column("received"), Op.LT, end),
                Condition(Column("group_id"), Op.IN, sorted(since)),
                _any_of(episodes),
            ],
            having=[Condition(onset, Op.GTE, lookback_start)],
            limit=Limit(len(since)),
        ),
        _REFERRER,
    )


def _title_windows(groups: Iterable[NewGroup]) -> list[TitleWindow]:
    """Partition groups into title lifetimes that every overlapping run agrees on.

    A group starts a lifetime unless its title had a group with an onset within a
    lifetime before it, and groups with an onset during a lifetime join it. Both
    rules look back at most one lifetime, so the onset and members of a lifetime
    that can still cross never depend on which older groups a run can see.
    """
    groups_by_title: dict[str, list[NewGroup]] = defaultdict(list)
    for group in groups:
        groups_by_title[group.title].append(group)

    windows: list[TitleWindow] = []
    for title, title_groups in groups_by_title.items():
        title_groups.sort(key=lambda group: (group.onset, group.id))
        current: list[NewGroup] = []
        previous: NewGroup | None = None
        for group in title_groups:
            if current and group.onset < current[0].onset + _ISSUE_LIFETIME:
                current.append(group)
            else:
                if current:
                    windows.append(TitleWindow(title, tuple(current)))
                # A title that kept recurring is not a new failure.
                recurring = previous is not None and group.onset < previous.onset + _ISSUE_LIFETIME
                current = [] if recurring else [group]
            previous = group
        if current:
            windows.append(TitleWindow(title, tuple(current)))
    return windows


def _title_candidates(
    organization: Organization,
    project: Project,
    environments: list[str],
    windows: Sequence[TitleWindow],
    thresholds: NewFailureThresholds | Mapping[Service, float],
    start: datetime,
    end: datetime,
) -> Iterator[TitleCandidate]:
    group_count = sum(len(window.groups) for window in windows)
    user = Column(ERROR_USER)
    known_user = Function("notEquals", [user, ""])
    interval_user = Function(
        "and", [Function("greaterOrEquals", [Column("received"), start]), known_user]
    )
    prior_user = Function(
        "and",
        [
            Function("less", [Column("received"), start]),
            # Count prior users within every window's bound, so this stays a lower
            # bound on what a replay of any window sees.
            Function(
                "greaterOrEquals",
                [Column("timestamp"), max(window.earliest_event for window in windows)],
            ),
            known_user,
        ],
    )
    rows = run_errors(
        organization,
        Query(
            match=Entity("events"),
            select=[
                Function("uniq", [user], "users"),
                Function("count", []),
                Function("uniqExactIf", [user, prior_user], "prior_users"),
                Function("uniqIf", [user, interval_user], "interval_users"),
            ],
            groupby=[error_env("env"), Column("group_id")],
            where=[
                *_window_conditions(project, windows, end),
                Condition(error_env(), Op.IN, environments),
            ],
            limit=Limit(len(environments) * group_count),
        ),
        _REFERRER,
    )
    stats: dict[tuple[str, int], tuple[float, float, float, float]] = {}
    for row in rows:
        users = number(row.get("users"))
        event_count = number(row.get("count()"))
        interval_users = number(row.get("interval_users"))
        prior_users = number(row.get("prior_users"))
        if users is None or event_count is None or interval_users is None or prior_users is None:
            continue
        stats[row["env"], row["group_id"]] = users, event_count, interval_users, prior_users

    for environment in environments:
        scope = FailureScope(project, environment, start, end, thresholds)
        for window in windows:
            members = [group for group in window.groups if (environment, group.id) in stats]
            if not members:
                continue
            member_users, member_events, member_interval_users, member_prior_users = zip(
                *(stats[environment, group.id] for group in members)
            )
            yield TitleCandidate(
                scope,
                window,
                tuple(members),
                estimated_users=sum(member_users),
                event_count=sum(member_events),
                interval_users=sum(member_interval_users),
                prior_users=max(member_prior_users),
            )


def _window_end(candidate: TitleCandidate) -> datetime:
    return min(candidate.window.onset + _ISSUE_LIFETIME, candidate.scope.end)


def _replay_windows(candidate: TitleCandidate) -> tuple[ThresholdWindow, ...] | None:
    """Return the title's threshold windows, or None if it cannot cross in this run."""
    scope = candidate.scope
    first_minute = _minute_floor(candidate.window.onset)
    last_observation = _observed_at(_window_end(candidate) - datetime.resolution)
    # Replay from issue onset, not the current poll's start. A prior crossing
    # must not become a new crossing just because the threshold changed.
    windows = tuple(scope.threshold_windows(first_minute + _MINUTE, last_observation + _MINUTE))
    max_threshold = max(window.threshold for window in windows)
    if candidate.event_count < min(max_threshold, _MIN_NEW_USERS):
        return None
    # Users first received before start were observed by start. If they already
    # meet the threshold in force at start, an earlier run reported the crossing.
    if any(
        window.start <= scope.start < window.end and candidate.prior_users >= window.threshold
        for window in windows
    ):
        return None
    return windows


def _collect_title_crossings(
    organization: Organization,
    candidate: TitleCandidate,
    windows: Sequence[ThresholdWindow],
    users_needed: int,
) -> Iterator[Episode]:
    scope, window = candidate.scope, candidate.window
    first_minute = _minute_floor(window.onset)
    window_end = _window_end(candidate)
    issue_ids = tuple(group.id for group in candidate.members)
    first_user_times = _first_user_times(
        organization,
        [
            *error_where(scope.project, window.earliest_event, window_end + _MAX_FUTURE_SKEW),
            Condition(Column("received"), Op.LT, window_end),
            Condition(error_env(), Op.EQ, scope.environment),
            *_group_conditions(candidate.members),
        ],
        users_needed,
    )
    for detected_at, threshold, users in _crossings(first_user_times, windows):
        if not scope.start < detected_at <= scope.end:
            continue
        yield Episode(
            series_key=SeriesKey(
                scope.project.id,
                scope.environment,
                Signal.NEW_ISSUE,
                Metric.COUNT_UNIQUE_USER,
                str(window.lead.id),
            ),
            change_type=ChangeType.NEW_FAILURE_MODE,
            start=as_minute(first_minute),
            actual=users,
            expected=threshold,
            confidence=0.9 if users >= threshold else 0.5,
            detected_at=as_minute(detected_at),
            peak_ratio=users / threshold,
            issue_ids=issue_ids,
        )


def _first_user_times(
    organization: Organization,
    conditions: Sequence[Condition | BooleanCondition],
    users_needed: int,
) -> Iterator[datetime]:
    # Deduplicate across all issues with this title before applying the limit: a flood
    # from one user must not hide later first occurrences from other users.
    user = Column(ERROR_USER)
    first_seen = Function("min", [Column("received")], "first_seen")
    where = [*conditions, Condition(user, Op.NEQ, "")]
    for offset in range(0, users_needed, _ISSUE_USER_PAGE_SIZE):
        limit = min(users_needed - offset, _ISSUE_USER_PAGE_SIZE)
        rows = run_errors(
            organization,
            Query(
                match=Entity("events"),
                select=[first_seen],
                where=where,
                groupby=[user],
                orderby=[
                    OrderBy(Column("first_seen"), Direction.ASC),
                    OrderBy(user, Direction.ASC),
                ],
                limit=Limit(limit),
                offset=Offset(offset) if offset else None,
            ),
            _REFERRER,
        )
        for row in rows:
            yield utc(row["first_seen"])
        if len(rows) < limit:
            break


def _crossings(
    first_user_times: Iterator[datetime], windows: Sequence[ThresholdWindow]
) -> Iterator[IssueCrossing]:
    weak, strong = _milestones(first_user_times, windows)
    # Keep earlier weak evidence, but do not emit two milestones at the same tick.
    if weak is not None and (strong is None or weak.detected_at < strong.detected_at):
        yield weak
    if strong is not None:
        yield strong


def _milestones(
    first_user_times: Iterator[datetime], windows: Sequence[ThresholdWindow]
) -> tuple[IssueCrossing | None, IssueCrossing | None]:
    """Find when the title reached the minimum users, and when it crossed its threshold."""
    users = 0
    weak = None
    observations = map(_observed_at, first_user_times)
    observed_at = next(observations, None)
    for start, end, threshold in windows:
        # The audience only grows, but a new hour can lower the threshold. It
        # can qualify the existing audience without any newly observed user.
        if users >= threshold:
            return weak, IssueCrossing(start, threshold, users)
        while observed_at is not None and observed_at < end:
            users += 1
            if users >= threshold:
                return weak, IssueCrossing(observed_at, threshold, users)
            if users == _MIN_NEW_USERS:
                weak = IssueCrossing(observed_at, threshold, users)
            observed_at = next(observations, None)
    return weak, None
