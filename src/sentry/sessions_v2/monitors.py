"""Session health monitors: alerts on health markers, and session-based SLOs.

One workflow-engine detector type (`session_health`) covers both. A monitor reads one rate of a
project's sessions from the sessions dataset, optionally per cohort (`groupBy`, each session
counted once under its last value of the attribute), and the detector's conditions turn the
value into issues. Automations pick those issues up like any detector's, so the actions are the
workflow engine's.

The rate (`metric`):

- `marker_rate`: the share of sessions a health marker matches (`markerId`: a default, a saved
  marker or `classifier:<attribute>`). Read live, so editing the marker changes the alert.
- `healthy_rate`, `crash_free_rate`: the platform's session health.
- `classifier_rate`: of the sessions a classifier looked at, the share it matched.

What the conditions compare (`kind` and `detection`):

- `kind: alert`, `detection: static`: the rate in the last `timeWindow` seconds.
- `kind: alert`, `detection: anomaly`: the z-score of that rate against the same hours of the same
  weekday over the last `SEASONAL_WEEKS` weeks, signed so a positive score is worse. A cohort
  with too few sessions in those hours (new, or quiet at that time of the week) is compared with
  the 7 days before instead, and every baseline is shrunk toward the monitor's rate over all
  cohorts, so a sparse cohort's 0% doesn't make any hit look like an anomaly. See
  `seasonal_baseline`.
- `kind: slo`: an objective over `sloWindowDays` (28 by default). `alertOn: burn_rate` compares
  the error budget's burn rate over `timeWindow`, confirmed by its last twelfth (the multiwindow
  burn-rate alert: a burn already over is not reported); `alertOn: budget_consumed` compares the
  share of the window's error budget already spent. Each run also stores the SLO's status
  (`SessionSloStatus`), which the SLO page reads instead of querying.

An SLO's objective is `objective`: the least healthy (or crash-free) share for those metrics,
or the most a marker or classifier may match for the others. The error budget is the bad share
the objective allows: `1 - objective` for the first, `objective` for the second.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, TypedDict, override

from sentry.exceptions import InvalidSearchQuery
from sentry.issues.grouptype import GroupType
from sentry.issues.issue_occurrence import IssueEvidence
from sentry.models.environment import Environment
from sentry.models.project import Project
from sentry.search.eap.sessions.classifiers import matched_and_classified_columns
from sentry.search.eap.sessions.state import active_window, mentions_classifier, use_last_state
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.marker_evaluation import (
    MarkerSpec,
    applicable_markers,
    valid_markers,
)
from sentry.sessions_v2.models import HealthMarkerKind, SessionSloStatus
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions
from sentry.utils import metrics
from sentry.workflow_engine.handlers.detector.base import (
    DetectorGroupValues,
    DetectorOccurrence,
    EventData,
)
from sentry.workflow_engine.handlers.detector.stateful import StatefulDetectorHandler
from sentry.workflow_engine.models import DataPacket, Detector
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.types import DetectorGroupKey

logger = logging.getLogger(__name__)

SESSIONS_COLUMN = "count_unique(session.id)"
Metric = Literal["marker_rate", "healthy_rate", "crash_free_rate", "classifier_rate"]
# The rates where higher is better; for the rest, higher is worse.
GOOD_METRICS = frozenset({"healthy_rate", "crash_free_rate"})
METRICS: tuple[Metric, ...] = ("marker_rate", "healthy_rate", "crash_free_rate", "classifier_rate")

DEFAULT_TIME_WINDOW = 60 * 60
DEFAULT_SLO_WINDOW_DAYS = 28
DEFAULT_MIN_SESSIONS = 20
# Cohorts evaluated at most, the most sessions first.
MAX_GROUPS = 50
# The flat baseline: the 7 days before the window. Used for a cohort the seasonal baseline has
# too little of.
ANOMALY_BASELINE = timedelta(days=7)
# The seasonal baseline: the same window at the same time of the week, this many weeks back.
SEASONAL_WEEKS = 4
SEASONAL_PERIOD = timedelta(days=7)
# Weeks with sessions a cohort needs for the seasonal baseline; with fewer, the flat one.
MIN_SEASONAL_WEEKS = 2
# Weeks needed to estimate how much the rate moves from week to week beyond chance.
MIN_DISPERSION_WEEKS = 3
# The burn-rate alert's short window is this fraction of its long one.
SHORT_WINDOW_FRACTION = 12
# A cohort's value as a group key: the workflow engine keeps 200 characters.
MAX_GROUP_KEY_LENGTH = 200
# The group key of a cohort with no value of the grouped attribute.
NO_VALUE_GROUP = "(none)"

_CONFIG = SearchResolverConfig(auto_fields=False, disable_aggregate_extrapolation=True)

CONFIG_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "description": "A session health monitor: an alert on a health marker, or a session SLO",
    "type": "object",
    "properties": {
        "kind": {
            "type": "string",
            "enum": ["alert", "slo"],
            "description": "An alert on a rate, or a service level objective",
        },
        "metric": {
            "type": "string",
            "enum": list(METRICS),
            "description": "The rate: a health marker's, healthy or crash-free sessions, or a "
            "classifier's",
        },
        "marker_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "description": "For marker_rate: the health marker's ID",
        },
        "classifier": {
            "type": "string",
            "pattern": "^[a-z0-9_.]{1,128}$",
            "description": "For classifier_rate: the classifier's result attribute",
        },
        "query": {
            "type": "string",
            "maxLength": 10_000,
            "description": "Sessions query narrowing the sessions the rate is over",
        },
        "group_by": {
            "type": ["string", "null"],
            "maxLength": 200,
            "description": "Session attribute to evaluate each cohort of on its own. Null for "
            "the whole project",
        },
        "environment": {
            "type": ["string", "null"],
            "maxLength": 64,
            "description": "Environment of the monitor. Null for all",
        },
        "detection": {
            "type": "string",
            "enum": ["static", "anomaly"],
            "description": "For alerts: the rate itself, or its z-score against the same time "
            "of the week over recent weeks",
        },
        "time_window": {
            "type": "integer",
            "minimum": 300,
            "maximum": 7 * 24 * 3600,
            "description": "Seconds the rate (or an SLO's burn rate) is read over",
        },
        "min_sessions": {
            "type": "integer",
            "minimum": 1,
            "maximum": 1_000_000,
            "description": "Fewest sessions a cohort needs to be evaluated",
        },
        "objective": {
            "type": "number",
            "exclusiveMinimum": 0,
            "exclusiveMaximum": 1,
            "description": "For SLOs: the least healthy share, or the most a marker or "
            "classifier may match",
        },
        "slo_window_days": {
            "type": "integer",
            "minimum": 1,
            "maximum": 30,
            "description": "For SLOs: days the objective is measured over",
        },
        "alert_on": {
            "type": "string",
            "enum": ["burn_rate", "budget_consumed"],
            "description": "For SLOs: alert on the error budget's burn rate, or its share spent",
        },
    },
    "required": ["kind", "metric"],
    "additionalProperties": False,
}


class MonitorConfig(TypedDict, total=False):
    kind: Literal["alert", "slo"]
    metric: Metric
    marker_id: str
    classifier: str
    query: str
    group_by: str | None
    environment: str | None
    detection: Literal["static", "anomaly"]
    time_window: int
    min_sessions: int
    objective: float
    slo_window_days: int
    alert_on: Literal["burn_rate", "budget_consumed"]


class MonitorConfigError(ValueError):
    """The monitor's config names something that no longer exists, e.g. a deleted marker."""


def is_good_metric(metric: str) -> bool:
    return metric in GOOD_METRICS


@dataclass(frozen=True)
class Cohort:
    """A cohort's sessions and the rate's hits (sessions matched, or healthy) among them."""

    sessions: float
    hits: float

    @property
    def rate(self) -> float:
        return self.hits / self.sessions if self.sessions else 0.0

    def bad_share(self, metric: str) -> float:
        return 1 - self.rate if is_good_metric(metric) else self.rate


BaselineKind = Literal["seasonal", "flat"]


@dataclass(frozen=True)
class Baseline:
    """What an anomaly alert expects of a cohort: the expected rate, how far it may move from
    week to week beyond chance (a variance of the rate), and the sessions behind it."""

    kind: BaselineKind
    rate: float
    sessions: float
    weeks: int = 0
    week_variance: float = 0.0


@dataclass(frozen=True)
class CohortValue:
    """What a cohort is evaluated on, and the numbers behind it for the issue."""

    value: float
    current: Cohort
    baseline: Cohort | None = None
    expected: Baseline | None = None
    short: Cohort | None = None
    burn_rate: float | None = None
    budget_consumed: float | None = None


@dataclass(frozen=True)
class SessionHealthPacket:
    evaluated_at: datetime
    cohorts: Mapping[DetectorGroupKey, CohortValue] = field(default_factory=dict)
    # What the rate is named in issues: the marker's or the classifier's name.
    rate_name: str = ""
    # Every window read, by its length back from `evaluated_at`: the SLO status reuses them.
    reads: Mapping[timedelta, Mapping[DetectorGroupKey, Cohort]] = field(default_factory=dict)


# What the rate is.


def monitor_config(detector: Detector) -> MonitorConfig:
    return MonitorConfig(**detector.config)  # type: ignore[typeddict-item]


def rate_name(config: MonitorConfig, marker: MarkerSpec | None) -> str:
    match config["metric"]:
        case "marker_rate":
            return marker.name if marker else config.get("marker_id", "Marker")
        case "healthy_rate":
            return "Healthy sessions"
        case "crash_free_rate":
            return "Crash-free sessions"
        case "classifier_rate":
            return marker.name if marker else config.get("classifier", "Classifier")


def find_marker(project: Project, marker_id: str) -> MarkerSpec:
    """The marker a monitor reads, as it is now. Raises MonitorConfigError when it is gone or
    doesn't apply to the project."""
    for marker in applicable_markers(project.organization, [project.id]):
        if marker.id == marker_id and marker.applies_to(project.id):
            if marker.kind == HealthMarkerKind.CONVERSATION:
                raise MonitorConfigError(
                    "Conversation markers are read from classifier results; alert on the "
                    "classifier's rate instead."
                )
            return marker
    raise MonitorConfigError(f"Health marker {marker_id} doesn't exist for this project.")


def rate_column(config: MonitorConfig, marker: MarkerSpec | None) -> str:
    match config["metric"]:
        case "marker_rate":
            if marker is None:
                raise MonitorConfigError("A marker rate needs a marker.")
            if "`" in marker.query:
                raise MonitorConfigError("A marker query can't contain a backtick.")
            return f"marker_rate(`{marker.query}`)"
        case "healthy_rate":
            return "healthy_rate()"
        case "crash_free_rate":
            return "crash_free_rate()"
        case "classifier_rate":
            classifier = config.get("classifier")
            if not classifier:
                raise MonitorConfigError("A classifier rate needs a classifier.")
            return f"classifier_rate({classifier})"


def resolve_marker(project: Project, config: MonitorConfig) -> MarkerSpec | None:
    if config["metric"] == "marker_rate":
        marker_id = config.get("marker_id")
        if not marker_id:
            raise MonitorConfigError("A marker rate needs a marker.")
        return find_marker(project, marker_id)
    if config["metric"] == "classifier_rate":
        attribute = config.get("classifier", "")
        for marker in applicable_markers(project.organization, [project.id]):
            if marker.id == f"classifier:{attribute}":
                return marker
    return None


def validate_monitor(project: Project, config: MonitorConfig) -> None:
    """Resolve the monitor's columns and query against the sessions dataset without running
    them. Raises MonitorConfigError or InvalidSearchQuery."""
    marker = resolve_marker(project, config)
    if marker is not None and config["metric"] == "marker_rate":
        if not valid_markers(SnubaParams(projects=[project]), [marker]):
            raise MonitorConfigError(f"Health marker {marker.name}'s query is not valid.")
    columns = [SESSIONS_COLUMN, rate_column(config, marker)]
    if config.get("group_by"):
        columns.insert(0, str(config["group_by"]))
    resolver = Sessions.get_resolver(SnubaParams(projects=[project]), _CONFIG)
    resolver.resolve_columns(columns)
    resolver.resolve_query(config.get("query") or "")
    if config["kind"] == "slo" and "objective" not in config:
        raise MonitorConfigError("An SLO needs an objective.")


# Queries.


def _params(
    project: Project, environment: str | None, start: datetime, end: datetime
) -> SnubaParams:
    environments: list[Environment | None] = []
    if environment:
        env = Environment.objects.filter(
            organization_id=project.organization_id, name=environment
        ).get_or_none()
        if env is None:
            raise MonitorConfigError(f"Environment {environment} doesn't exist.")
        environments = [env]
    return SnubaParams(
        start=start,
        end=end,
        projects=[project],
        organization=project.organization,
        environments=environments,
    )


def _float(value: Any) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def group_key(value: Any) -> str:
    if value in (None, ""):
        return NO_VALUE_GROUP
    return str(value)[:MAX_GROUP_KEY_LENGTH]


def fetch_cohorts(
    project: Project,
    config: MonitorConfig,
    column: str,
    start: datetime,
    end: datetime,
    referrer: str,
) -> dict[DetectorGroupKey, Cohort]:
    """The sessions in the window and the rate's hits among them, for the whole project (under
    None) or per value of `group_by`.

    Read from the sessions' last state, one row per session and no cap on sessions: a session
    is in the window when its newest update is (it was active in it), under its last value of
    `group_by`. With the option `sessions-v2.query.two-step-fallback`, or a `group_by` only rows
    added to the session carry (`agent.model`, a verdict), from the session rows."""
    group_by = config.get("group_by") or None
    # A classifier's rate is out of the sessions it looked at: read both counts.
    parts = matched_and_classified_columns(column)
    rate_columns = list(parts) if parts else [column]
    columns = [*([group_by] if group_by else []), SESSIONS_COLUMN, *rate_columns]
    query = config.get("query") or ""
    common: dict[str, Any] = dict(
        selected_columns=columns,
        orderby=[f"-{SESSIONS_COLUMN}"] if group_by else None,
        offset=0,
        limit=MAX_GROUPS if group_by else 1,
        referrer=referrer,
        config=_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    # The last state is the session's newest update, which never has an added row's attributes:
    # grouped by one, every session would be in the no-value group.
    if use_last_state() and not (group_by and mentions_classifier(group_by)):
        read_from, active = active_window(start)
        results = Sessions.run_last_state_table_query(
            params=_params(project, config.get("environment"), read_from, end),
            query_string=query,
            state_query=active,
            **common,
        )
    else:
        results = Sessions.run_table_query(
            params=_params(project, config.get("environment"), start, end),
            query_string=query,
            **common,
        )
    out: dict[DetectorGroupKey, Cohort] = {}
    for row in results.get("data", []):
        sessions = _float(row.get(SESSIONS_COLUMN))
        if not sessions:
            continue
        key = group_key(row.get(group_by)) if group_by else None
        if parts:
            looked_at = _float(row.get(parts[1]))
            if looked_at:
                out[key] = Cohort(looked_at, _float(row.get(parts[0])))
            continue
        out[key] = Cohort(sessions, _float(row.get(column)) * sessions)
    return out


def _total(cohorts: Sequence[Cohort]) -> Cohort:
    return Cohort(sum(c.sessions for c in cohorts), sum(c.hits for c in cohorts))


def seasonal_baseline(
    weeks: Sequence[Cohort | None],
    flat: Cohort | None,
    prior: Cohort | None,
    min_sessions: int,
) -> Baseline | None:
    """A cohort's expected rate now, from the same hours of the same weekday in past weeks.

    - The expected rate is the weeks' sessions pooled, shrunk toward `prior` (the monitor's
      rate over every cohort in the same weeks) with the weight of `min_sessions` sessions: a
      cohort with a few hundred sessions keeps its own rate, one with a handful takes mostly
      the prior's, and a 0% on 3 sessions never becomes an expected 0%.
    - How much the rate moves from week to week beyond chance (`week_variance`), from at least
      `MIN_DISPERSION_WEEKS` weeks: the variance of the weekly rates, less the part their
      sessions alone explain. A rate that is always noisy at this hour then needs a larger
      move to count.
    - A cohort with fewer than `MIN_SEASONAL_WEEKS` weeks of sessions, or fewer than
      `min_sessions` over them, is compared with `flat` (the 7 days before the window) instead,
      shrunk the same way. None when it has too few sessions there too.
    """
    present = [w for w in weeks if w is not None and w.sessions > 0]
    pooled = _total(present)
    kind: BaselineKind = "seasonal"
    if len(present) < MIN_SEASONAL_WEEKS or pooled.sessions < min_sessions:
        if flat is None or flat.sessions < min_sessions:
            return None
        kind, pooled, present = "flat", flat, []

    weight = float(min_sessions) if prior is not None and prior.sessions > 0 else 0.0
    prior_rate = prior.rate if prior is not None else 0.0
    rate = (pooled.hits + weight * prior_rate) / (pooled.sessions + weight)

    week_variance = 0.0
    if len(present) >= MIN_DISPERSION_WEEKS:
        rates = [w.rate for w in present]
        mean = sum(rates) / len(rates)
        observed = sum((r - mean) ** 2 for r in rates) / (len(rates) - 1)
        chance = sum(rate * (1 - rate) / w.sessions for w in present) / len(present)
        week_variance = max(0.0, observed - chance)
    return Baseline(
        kind=kind,
        rate=rate,
        sessions=pooled.sessions,
        weeks=len(present),
        week_variance=week_variance,
    )


def anomaly_z(current: Cohort, baseline: Baseline) -> float | None:
    """The z-score of the current rate against the expected one: the current window's chance
    variation at the expected rate, the expected rate's own uncertainty, and the week-to-week
    movement. Positive is a higher rate than expected."""
    if not current.sessions or not baseline.sessions:
        return None
    p = baseline.rate
    variance = p * (1 - p) * (1 / current.sessions + 1 / baseline.sessions) + baseline.week_variance
    if variance <= 0:
        return None
    return (current.rate - p) / math.sqrt(variance)


def error_budget(config: MonitorConfig) -> float:
    """The bad share the objective allows."""
    objective = float(config["objective"])
    return 1 - objective if is_good_metric(config["metric"]) else objective


def burn_rate(cohort: Cohort, config: MonitorConfig) -> float:
    """How many times faster than the objective allows the budget is being spent: 1 spends
    exactly the window's budget over the window."""
    budget = error_budget(config)
    return cohort.bad_share(config["metric"]) / budget if budget > 0 else 0.0


def evaluate_monitor(detector: Detector, now: datetime) -> SessionHealthPacket:
    """The monitor's value for each cohort with at least `min_sessions` sessions."""
    project = detector.project
    assert project is not None
    config = monitor_config(detector)
    marker = resolve_marker(project, config)
    column = rate_column(config, marker)
    min_sessions = int(config.get("min_sessions", DEFAULT_MIN_SESSIONS))
    window = timedelta(seconds=int(config.get("time_window", DEFAULT_TIME_WINDOW)))
    name = rate_name(config, marker)

    reads: dict[timedelta, dict[DetectorGroupKey, Cohort]] = {}

    def fetch(start: datetime, end: datetime, referrer: Referrer) -> dict[DetectorGroupKey, Cohort]:
        cohorts = fetch_cohorts(project, config, column, start, end, referrer.value)
        if end == now:
            reads[now - start] = cohorts
        return cohorts

    def packet() -> SessionHealthPacket:
        return SessionHealthPacket(evaluated_at=now, cohorts=cohorts, rate_name=name, reads=reads)

    current = fetch(now - window, now, Referrer.SESSIONS_V2_MONITORS_CURRENT)
    cohorts: dict[DetectorGroupKey, CohortValue] = {}

    if config["kind"] == "alert":
        if config.get("detection") == "anomaly":
            evaluated = [k for k, c in current.items() if c.sessions >= min_sessions]
            if not evaluated:
                return packet()
            weeks = [
                fetch(
                    now - window - SEASONAL_PERIOD * week,
                    now - SEASONAL_PERIOD * week,
                    Referrer.SESSIONS_V2_MONITORS_BASELINE,
                )
                for week in range(1, SEASONAL_WEEKS + 1)
            ]
            # The monitor's rate over every cohort in the same weeks: what a sparse cohort's
            # baseline is shrunk toward.
            prior = _total([c for week in weeks for c in week.values()])
            flat: dict[DetectorGroupKey, Cohort] | None = None
            for key in evaluated:
                cohort = current[key]
                by_week = [week.get(key) for week in weeks]
                present = [w for w in by_week if w is not None and w.sessions > 0]
                if (
                    len(present) < MIN_SEASONAL_WEEKS or _total(present).sessions < min_sessions
                ) and flat is None:
                    # Read only when a cohort needs it.
                    flat = fetch(
                        now - window - ANOMALY_BASELINE,
                        now - window,
                        Referrer.SESSIONS_V2_MONITORS_BASELINE,
                    )
                expected = seasonal_baseline(by_week, (flat or {}).get(key), prior, min_sessions)
                if expected is None:
                    continue
                z = anomaly_z(cohort, expected)
                if z is None:
                    continue
                cohorts[key] = CohortValue(
                    value=round(-z if is_good_metric(config["metric"]) else z, 4),
                    current=cohort,
                    baseline=Cohort(expected.sessions, expected.rate * expected.sessions),
                    expected=expected,
                )
        else:
            for key, cohort in current.items():
                if cohort.sessions >= min_sessions:
                    cohorts[key] = CohortValue(value=round(cohort.rate, 6), current=cohort)
        return packet()

    # An SLO.
    if config.get("alert_on", "burn_rate") == "budget_consumed":
        days = int(config.get("slo_window_days", DEFAULT_SLO_WINDOW_DAYS))
        whole = fetch(now - timedelta(days=days), now, Referrer.SESSIONS_V2_MONITORS_SLO)
        for key, cohort in whole.items():
            if cohort.sessions < min_sessions:
                continue
            consumed = burn_rate(cohort, config)
            cohorts[key] = CohortValue(
                value=round(consumed, 4), current=cohort, budget_consumed=round(consumed, 4)
            )
        return packet()

    short = fetch(now - window / SHORT_WINDOW_FRACTION, now, Referrer.SESSIONS_V2_MONITORS_SHORT)
    for key, cohort in current.items():
        if cohort.sessions < min_sessions:
            continue
        long_burn = burn_rate(cohort, config)
        short_cohort = short.get(key)
        # No sessions in the short window: nothing is burning now.
        short_burn = burn_rate(short_cohort, config) if short_cohort else 0.0
        value = min(long_burn, short_burn)
        cohorts[key] = CohortValue(
            value=round(value, 4),
            current=cohort,
            short=short_cohort,
            burn_rate=round(long_burn, 4),
        )
    return packet()


# The detector.


def _percent(value: float) -> str:
    return f"{value:.2%}"


def describe(config: MonitorConfig, name: str, key: DetectorGroupKey, value: CohortValue) -> str:
    where = f" for {config.get('group_by')}={key}" if key is not None else ""
    sessions = f"{value.current.sessions:.0f} sessions"
    if config["kind"] == "slo":
        objective = float(config["objective"])
        target = (
            f"{name} at least {_percent(objective)}"
            if is_good_metric(config["metric"])
            else f"{name} under {_percent(objective)}"
        )
        if value.budget_consumed is not None:
            return (
                f"{_percent(value.budget_consumed)} of the error budget spent{where} "
                f"(objective: {target}; {_percent(value.current.rate)} over {sessions})"
            )
        return (
            f"Burning the error budget {value.burn_rate or 0:.1f}x{where} "
            f"(objective: {target}; {_percent(value.current.rate)} over {sessions})"
        )
    if value.expected is not None:
        when = (
            f"at this time over the last {value.expected.weeks} weeks"
            if value.expected.kind == "seasonal"
            else "over the previous week"
        )
        return (
            f"{name} {_percent(value.current.rate)}{where}, against "
            f"{_percent(value.expected.rate)} {when} (z {value.value:+.1f}, {sessions})"
        )
    if value.baseline is not None:
        return (
            f"{name} {_percent(value.current.rate)}{where}, against "
            f"{_percent(value.baseline.rate)} over the previous week (z {value.value:+.1f}, "
            f"{sessions})"
        )
    return f"{name} {_percent(value.current.rate)}{where} ({sessions})"


class SessionHealthDetectorHandler(StatefulDetectorHandler[SessionHealthPacket, float]):
    @property
    def group_type(self) -> type[GroupType]:
        from sentry.sessions_v2.grouptype import SessionHealthGroupType

        return SessionHealthGroupType

    @override
    def extract_dedupe_value(self, data_packet: DataPacket[SessionHealthPacket]) -> int:
        return int(data_packet.packet.evaluated_at.timestamp())

    @override
    def extract_value(
        self, data_packet: DataPacket[SessionHealthPacket]
    ) -> DetectorGroupValues[float]:
        return DetectorGroupValues(
            {key: cohort.value for key, cohort in data_packet.packet.cohorts.items()}
        )

    @override
    def create_occurrence(
        self,
        evaluation: DetectorEvaluation,
        data_packet: DataPacket[SessionHealthPacket],
    ) -> tuple[DetectorOccurrence, EventData]:
        key = evaluation.data["group_key"]
        packet = data_packet.packet
        cohort = packet.cohorts[key]
        config = monitor_config(self.detector)
        description = describe(config, packet.rate_name, key, cohort)
        project = self.detector.project
        assert project is not None
        kind = "SLO" if config["kind"] == "slo" else "Session health"
        title = f"{kind}: {self.detector.name}"
        group_by = config.get("group_by")
        evidence: list[IssueEvidence] = [
            IssueEvidence(name="Session health", value=description, important=True),
        ]
        if group_by and key is not None:
            evidence.append(
                IssueEvidence(name="Cohort", value=f"{group_by}={key}", important=False)
            )

        occurrence = DetectorOccurrence(
            issue_title=title,
            subtitle=description,
            evidence_data={
                "kind": config["kind"],
                "metric": config["metric"],
                "rate_name": packet.rate_name,
                "group_by": group_by,
                "cohort": key,
                "value": cohort.value,
                "rate": round(cohort.current.rate, 6),
                "sessions": cohort.current.sessions,
                "baseline_rate": (
                    round(cohort.baseline.rate, 6) if cohort.baseline is not None else None
                ),
                "baseline_kind": cohort.expected.kind if cohort.expected else None,
                "baseline_weeks": cohort.expected.weeks if cohort.expected else None,
                "burn_rate": cohort.burn_rate,
                "budget_consumed": cohort.budget_consumed,
                "objective": config.get("objective"),
            },
            evidence_display=evidence,
            type=self.group_type,
            level="warning",
            culprit=f"{group_by}={key}" if group_by and key is not None else project.slug,
            priority=evaluation.priority,
            detection_time=packet.evaluated_at,
        )
        tags: dict[str, str] = {"session_health.kind": config["kind"]}
        if group_by and key is not None and key != NO_VALUE_GROUP:
            tags[group_by] = key
        event_data: EventData = {"platform": project.platform or "other", "tags": tags}
        if config.get("environment"):
            event_data["environment"] = config["environment"]
        if group_by and group_by.startswith("flags.") and key not in (None, NO_VALUE_GROUP):
            # The cohort's flag as the event's flag, for the issue page's suspect flags.
            value: bool | str = {"true": True, "false": False}.get(str(key).lower(), str(key))
            event_data["contexts"] = {
                "flags": {"values": [{"flag": group_by.removeprefix("flags."), "result": value}]}
            }
        return occurrence, event_data


def run_session_health_monitor(detector: Detector, now: datetime) -> SessionHealthPacket | None:
    """Evaluate the monitor and run it through the workflow engine: opens, updates and resolves
    its issues. Returns None when its config no longer resolves (e.g. its marker was deleted)."""
    from sentry.workflow_engine.processors.detector import process_detectors

    is_slo = monitor_config(detector).get("kind") == "slo"
    try:
        packet = evaluate_monitor(detector, now)
    except (MonitorConfigError, InvalidSearchQuery) as error:
        logger.info(
            "sessions_v2.monitors.invalid",
            extra={"detector_id": detector.id, "error": str(error)},
        )
        metrics.incr("sessions_v2.monitors.invalid")
        if is_slo:
            store_slo_status(detector, now, [], error=str(error))
        return None
    process_detectors(DataPacket(source_id=str(detector.id), packet=packet), [detector])
    metrics.incr("sessions_v2.monitors.evaluated", amount=len(packet.cohorts))
    if is_slo and slo_status_due(detector, now):
        store_slo_status(detector, now, slo_status(detector, now, packet.reads))
    return packet


def evaluation_interval(detector: Detector) -> timedelta:
    """How often a monitor is evaluated: a twelfth of its window, between 5 minutes and an
    hour. An SLO's budget moves slowly, so it is read hourly."""
    config = monitor_config(detector)
    if config.get("kind") == "slo" and config.get("alert_on") == "budget_consumed":
        return timedelta(hours=1)
    window = int(config.get("time_window", DEFAULT_TIME_WINDOW))
    return timedelta(seconds=min(max(window // SHORT_WINDOW_FRACTION, 300), 3600))


def is_due(detector: Detector, now: datetime) -> bool:
    """Whether the scheduler, which runs every 5 minutes, evaluates the monitor now. Monitors
    are spread over the interval by id."""
    step = int(evaluation_interval(detector).total_seconds() // 300)
    return (int(now.timestamp() // 300) - detector.id) % step == 0


# SLO status, for the SLO page.


class SloCohortStatus(TypedDict):
    cohort: str | None
    sessions: float
    rate: float
    attainment: float
    budgetConsumed: float
    budgetRemaining: float
    burnRates: dict[str, float | None]
    met: bool


BURN_WINDOWS: Sequence[tuple[str, timedelta]] = (
    ("1h", timedelta(hours=1)),
    ("6h", timedelta(hours=6)),
    ("3d", timedelta(days=3)),
)


def slo_status(
    detector: Detector,
    now: datetime,
    reads: Mapping[timedelta, Mapping[DetectorGroupKey, Cohort]] | None = None,
) -> list[SloCohortStatus]:
    """Each cohort's attainment over the SLO window, the error budget spent and left, and the
    burn rate over 1 hour, 6 hours and 3 days. A window in `reads` (what the monitor's own
    evaluation just read, by length back from `now`) isn't read again."""
    project = detector.project
    assert project is not None
    config = monitor_config(detector)
    marker = resolve_marker(project, config)
    column = rate_column(config, marker)
    days = int(config.get("slo_window_days", DEFAULT_SLO_WINDOW_DAYS))
    known = dict(reads or {})

    def fetch(length: timedelta) -> Mapping[DetectorGroupKey, Cohort]:
        if length not in known:
            known[length] = fetch_cohorts(
                project, config, column, now - length, now, Referrer.SESSIONS_V2_MONITORS_SLO.value
            )
        return known[length]

    whole = fetch(timedelta(days=days))
    burns = {label: fetch(window) for label, window in BURN_WINDOWS}
    min_sessions = int(config.get("min_sessions", DEFAULT_MIN_SESSIONS))
    out: list[SloCohortStatus] = []
    for key, cohort in whole.items():
        if cohort.sessions < min_sessions:
            continue
        consumed = burn_rate(cohort, config)
        out.append(
            {
                "cohort": key,
                "sessions": cohort.sessions,
                "rate": round(cohort.rate, 6),
                "attainment": round(1 - cohort.bad_share(config["metric"]), 6),
                "budgetConsumed": round(consumed, 4),
                "budgetRemaining": round(1 - consumed, 4),
                "burnRates": {
                    label: (
                        round(burn_rate(burns[label][key], config), 4)
                        if key in burns[label]
                        else None
                    )
                    for label, _ in BURN_WINDOWS
                },
                "met": consumed <= 1,
            }
        )
    out.sort(key=lambda row: -row["budgetConsumed"])
    return out


# The stored status: what the SLO page reads.


class StoredSloStatus(TypedDict):
    evaluatedAt: datetime | None
    cohorts: list[SloCohortStatus]
    error: str | None


# The stored status is refreshed at most this often. A burn-rate SLO is evaluated every 5
# minutes, but only reads its burn windows; the status also reads the whole SLO window.
SLO_STATUS_REFRESH = timedelta(minutes=15)


def slo_status_due(detector: Detector, now: datetime) -> bool:
    stored = SessionSloStatus.objects.filter(detector=detector).get_or_none()
    if stored is None or stored.error is not None:
        return True
    return now - stored.evaluated_at >= SLO_STATUS_REFRESH


def store_slo_status(
    detector: Detector, now: datetime, cohorts: list[SloCohortStatus], error: str | None = None
) -> None:
    """Keep the SLO's latest status. A run older than the one stored doesn't overwrite it."""
    stored = SessionSloStatus.objects.filter(detector=detector).get_or_none()
    if stored is not None and stored.evaluated_at > now:
        return
    SessionSloStatus.objects.update_or_create(
        detector=detector,
        defaults={"evaluated_at": now, "cohorts": cohorts, "error": error},
    )
    metrics.incr("sessions_v2.monitors.slo_status_stored", tags={"ok": error is None})


def stored_slo_statuses(detectors: Sequence[Detector], now: datetime) -> dict[int, StoredSloStatus]:
    """Each SLO's last stored status, in one query. An SLO the monitor task hasn't evaluated
    yet (just created, or disabled since before statuses were stored) is evaluated once here
    and stored, so the page doesn't query it again."""
    rows = {row.detector_id: row for row in SessionSloStatus.objects.filter(detector__in=detectors)}
    out: dict[int, StoredSloStatus] = {}
    for detector in detectors:
        row = rows.get(detector.id)
        if row is None:
            error = None
            cohorts: list[SloCohortStatus] = []
            try:
                cohorts = slo_status(detector, now)
            except (MonitorConfigError, InvalidSearchQuery) as exc:
                error = str(exc)
            store_slo_status(detector, now, cohorts, error=error)
            out[detector.id] = {"evaluatedAt": now, "cohorts": cohorts, "error": error}
            continue
        out[detector.id] = {
            "evaluatedAt": row.evaluated_at,
            "cohorts": list(row.cohorts or []),
            "error": row.error,
        }
    return out
