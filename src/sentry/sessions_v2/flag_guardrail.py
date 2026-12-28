"""Flag rollout guardrails: while a feature flag rolls out, compare the sessions that had it on
with the sessions that had it off, in the same release and cohort, and act when the flag-on
sessions are worse.

A guardrail is a workflow-engine detector (`flag_rollout_guardrail`) on one project and one flag.
Every few minutes it reads the project's sessions over its window, each session once under its
last value of the flag, grouped by release, and by release and each cohort attribute
(`browser.name` by default). For each group with enough sessions in both arms it compares the bad
share (unhealthy, crashed, or a health marker's rate) of the flag-on arm with the flag-off arm:

- `excess`: the flag-on bad share minus the flag-off bad share, in absolute share;
- `z`: the two-proportion z-score of that difference, shown for reading only;
- `p`: an always-valid p-value from a mixture sequential probability ratio test (mSPRT).

The guardrail looks at the same rollout every few minutes. A fixed-sample test (z past a bar)
read that often finds a difference sooner or later even when there is none: the more looks, the
more false issues. The mSPRT's p-value holds however often it is read: the chance that it ever
falls under `alpha` while the flag changes nothing is at most `alpha`, over all the looks at a
window of sessions. See `SequentialTest`.

The value the detector's conditions compare is the excess when it is significant (the always-
valid p-value under `alpha`), else 0. So the conditions are thresholds on the excess, and a
difference that could be noise never opens an issue. A release-wide group is left out while a
cohort of the same release is significantly worse: the cohort names who it hurts, and one issue
is enough.

Issues are Session Health issues, so they reach Issues and the automations like every monitor's.
When a group goes to high priority and the guardrail has a rollback target, the guardrail also
calls the flag provider to turn the flag off (`call_rollback`): a LaunchDarkly flag trigger, an
Unleash or Statsig API call, or a generic webhook signed with the organization's generic flag
signing secret, the one its inbound audit-log hook already uses.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, TypedDict, override

from django.utils import timezone

from sentry.exceptions import InvalidSearchQuery
from sentry.issues.grouptype import GroupType
from sentry.issues.issue_occurrence import IssueEvidence, IssueOccurrence
from sentry.models.environment import Environment
from sentry.models.project import Project
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.marker_evaluation import MarkerSpec, applicable_markers
from sentry.sessions_v2.models import FlagGuardrailRollback, HealthMarkerKind
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions
from sentry.utils import json, metrics
from sentry.workflow_engine.handlers.detector.base import (
    DetectorGroupValues,
    DetectorOccurrence,
    EventData,
)
from sentry.workflow_engine.handlers.detector.stateful import StatefulDetectorHandler
from sentry.workflow_engine.handlers.detector_outcome import DetectorOutcome
from sentry.workflow_engine.models import DataPacket, Detector, DetectorState
from sentry.workflow_engine.processors import DetectorEvaluation
from sentry.workflow_engine.types import DetectorGroupKey, DetectorPriorityLevel

logger = logging.getLogger(__name__)

SESSIONS_COLUMN = "count_unique(session.id)"
Metric = Literal["healthy_rate", "crash_free_rate", "marker_rate"]
METRICS: tuple[Metric, ...] = ("healthy_rate", "crash_free_rate", "marker_rate")
# Higher is better for these; for a marker, higher is worse.
GOOD_METRICS = frozenset({"healthy_rate", "crash_free_rate"})

DEFAULT_COHORTS = ("browser.name",)
DEFAULT_TIME_WINDOW = 6 * 60 * 60
DEFAULT_MIN_SESSIONS = 20
# The sequential test: the most false alarms per group over the looks at one window, and the
# scale of the excess (in absolute bad share) the mixture expects. A smaller tau is quicker on
# small excesses and slower on large ones.
DEFAULT_ALPHA = 0.01
DEFAULT_TAU = 0.05
# Releases and cohort values evaluated at most per read.
MAX_GROUPS = 200
MAX_GROUP_KEY_LENGTH = 200
# Group keys: the release alone, or `<release> · <attribute>=<value>`.
COHORT_SEPARATOR = " · "
# The flag provider is called at most once per guardrail in this long.
ROLLBACK_COOLDOWN = timedelta(hours=1)
ROLLBACK_TIMEOUT = 10

_CONFIG = SearchResolverConfig(auto_fields=False, disable_aggregate_extrapolation=True)

CONFIG_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "description": "A flag rollout guardrail: flag-on against flag-off sessions",
    "type": "object",
    "properties": {
        "flag": {
            "type": "string",
            "pattern": "^[A-Za-z0-9_.:-]{1,200}$",
            "description": "The flag's key, as sessions carry it under flags.<key>",
        },
        "treatment": {
            "type": "string",
            "minLength": 1,
            "maxLength": 200,
            "description": "The flag's value of the rolled-out arm (true by default)",
        },
        "control": {
            "type": "string",
            "minLength": 1,
            "maxLength": 200,
            "description": "The flag's value it is compared with (false by default)",
        },
        "metric": {
            "type": "string",
            "enum": list(METRICS),
            "description": "What is bad: unhealthy, crashed, or a health marker's match",
        },
        "marker_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "description": "For marker_rate: the health marker's ID",
        },
        "cohorts": {
            "type": "array",
            "items": {"type": "string", "pattern": "^[A-Za-z0-9_.:-]{1,200}$"},
            "maxItems": 5,
            "description": "Session attributes each value of which is compared on its own",
        },
        "query": {
            "type": "string",
            "maxLength": 10_000,
            "description": "Sessions query narrowing the sessions compared",
        },
        "environment": {"type": ["string", "null"], "maxLength": 64},
        "time_window": {"type": "integer", "minimum": 900, "maximum": 7 * 24 * 3600},
        "min_sessions": {"type": "integer", "minimum": 1, "maximum": 1_000_000},
        "alpha": {
            "type": "number",
            "minimum": 0.0001,
            "maximum": 0.2,
            "description": "The most false alarms per group over every look at its window",
        },
        "tau": {
            "type": "number",
            "minimum": 0.001,
            "maximum": 1,
            "description": "The excess bad share the sequential test is tuned to find",
        },
        # Ignored: the fixed-sample z bar the sequential test replaced. Accepted so guardrails
        # made with it still validate.
        "min_z": {"type": "number", "minimum": 1, "maximum": 10},
    },
    "required": ["flag", "metric"],
    "additionalProperties": False,
}


class GuardrailConfig(TypedDict, total=False):
    flag: str
    treatment: str
    control: str
    metric: Metric
    marker_id: str
    cohorts: list[str]
    query: str
    environment: str | None
    time_window: int
    min_sessions: int
    alpha: float
    tau: float
    min_z: float


class GuardrailConfigError(ValueError):
    """The guardrail names something that no longer exists, e.g. a deleted marker."""


def guardrail_config(detector: Detector) -> GuardrailConfig:
    return GuardrailConfig(**detector.config)  # type: ignore[typeddict-item]


def flag_attribute(flag: str) -> str:
    return f"flags.{flag}"


# The comparison.


@dataclass(frozen=True)
class Arm:
    """One arm's sessions and its bad ones."""

    sessions: float
    bad: float

    @property
    def bad_share(self) -> float:
        return self.bad / self.sessions if self.sessions else 0.0


@dataclass(frozen=True)
class Comparison:
    release: str
    cohort: tuple[str, str] | None
    treatment: Arm
    control: Arm

    @property
    def excess(self) -> float:
        return self.treatment.bad_share - self.control.bad_share

    @property
    def z(self) -> float | None:
        return two_proportion_z(self.treatment, self.control)

    @property
    def rollout_share(self) -> float:
        total = self.treatment.sessions + self.control.sessions
        return self.treatment.sessions / total if total else 0.0

    @property
    def key(self) -> str:
        return group_key(self.release, self.cohort)


def group_key(release: str, cohort: tuple[str, str] | None) -> str:
    if cohort is None:
        return release[:MAX_GROUP_KEY_LENGTH]
    return f"{release}{COHORT_SEPARATOR}{cohort[0]}={cohort[1]}"[:MAX_GROUP_KEY_LENGTH]


def two_proportion_z(treatment: Arm, control: Arm) -> float | None:
    """The z-score of the treatment's bad share against the control's, pooled. Positive is
    worse with the flag on."""
    if not treatment.sessions or not control.sessions:
        return None
    pooled = (treatment.bad + control.bad) / (treatment.sessions + control.sessions)
    variance = pooled * (1 - pooled) * (1 / treatment.sessions + 1 / control.sessions)
    if variance <= 0:
        return None
    return (treatment.bad_share - control.bad_share) / math.sqrt(variance)


def excess_variance(treatment: Arm, control: Arm) -> float | None:
    """The variance of the excess if the flag changed nothing: both arms at the pooled bad
    share."""
    if not treatment.sessions or not control.sessions:
        return None
    pooled = (treatment.bad + control.bad) / (treatment.sessions + control.sessions)
    variance = pooled * (1 - pooled) * (1 / treatment.sessions + 1 / control.sessions)
    return variance if variance > 0 else None


@dataclass(frozen=True)
class SequentialTest:
    """A one-sided mixture sequential probability ratio test (mSPRT) of the excess.

    The excess is roughly normal with variance V (`excess_variance`). Against "the flag changed
    nothing" (excess 0) the test weighs every true excess d under a normal mixture N(0, tau²),
    which gives the likelihood ratio

        Λ = sqrt(V / (V + tau²)) · exp(tau² · excess² / (2 · V · (V + tau²)))

    Under no change Λ is a martingale over the sessions as they come in, so by Ville's
    inequality it passes 1/alpha with chance at most alpha, at any look, however many there are.
    The always-valid p-value is min(1, 1/Λ), and only a worse flag-on arm counts (one-sided,
    which is more conservative still).

    The guarantee is for one stream of sessions growing from a fixed start. The guardrail reads
    a sliding window, so it holds over the looks at each window's sessions, rather than over
    the rollout's whole life: roughly alpha false alarms per group per window length, where a
    repeated z-test had that chance at every look.
    """

    alpha: float = DEFAULT_ALPHA
    tau: float = DEFAULT_TAU

    @classmethod
    def from_config(cls, config: GuardrailConfig) -> SequentialTest:
        return cls(
            alpha=float(config.get("alpha", DEFAULT_ALPHA)),
            tau=float(config.get("tau", DEFAULT_TAU)),
        )

    def log_likelihood_ratio(self, comparison: Comparison) -> float | None:
        variance = excess_variance(comparison.treatment, comparison.control)
        if variance is None:
            return None
        tau2 = self.tau * self.tau
        return 0.5 * math.log(variance / (variance + tau2)) + (
            tau2 * comparison.excess**2 / (2 * variance * (variance + tau2))
        )

    def p_value(self, comparison: Comparison) -> float | None:
        """The always-valid p-value: 1 when the flag-on arm is no worse."""
        log_ratio = self.log_likelihood_ratio(comparison)
        if log_ratio is None:
            return None
        if comparison.excess <= 0 or log_ratio <= 0:
            return 1.0
        return math.exp(-log_ratio)

    def is_significant(self, comparison: Comparison) -> bool:
        p = self.p_value(comparison)
        return p is not None and p <= self.alpha and comparison.excess > 0

    def guarded_value(self, comparison: Comparison) -> float:
        """What the detector's conditions compare: the excess when it is significant, else 0."""
        return round(comparison.excess, 6) if self.is_significant(comparison) else 0.0


def is_significant(comparison: Comparison, test: SequentialTest) -> bool:
    return test.is_significant(comparison)


def guarded_value(comparison: Comparison, test: SequentialTest) -> float:
    return test.guarded_value(comparison)


# Queries.


def _float(value: Any) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _flag_value(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).lower() if str(value).lower() in ("true", "false") else str(value)


def resolve_marker(project: Project, config: GuardrailConfig) -> MarkerSpec | None:
    if config["metric"] != "marker_rate":
        return None
    marker_id = config.get("marker_id")
    if not marker_id:
        raise GuardrailConfigError("A marker rate needs a marker.")
    for marker in applicable_markers(project.organization, [project.id]):
        if marker.id == marker_id and marker.applies_to(project.id):
            if marker.kind == HealthMarkerKind.CONVERSATION:
                raise GuardrailConfigError("Conversation markers can't guard a rollout.")
            return marker
    raise GuardrailConfigError(f"Health marker {marker_id} doesn't exist for this project.")


def rate_column(config: GuardrailConfig, marker: MarkerSpec | None) -> str:
    match config["metric"]:
        case "healthy_rate":
            return "healthy_rate()"
        case "crash_free_rate":
            return "crash_free_rate()"
        case "marker_rate":
            if marker is None:
                raise GuardrailConfigError("A marker rate needs a marker.")
            if "`" in marker.query:
                raise GuardrailConfigError("A marker query can't contain a backtick.")
            return f"marker_rate(`{marker.query}`)"
    raise GuardrailConfigError(f"Unknown metric {config['metric']}.")


def rate_name(config: GuardrailConfig, marker: MarkerSpec | None) -> str:
    match config["metric"]:
        case "healthy_rate":
            return "Unhealthy sessions"
        case "crash_free_rate":
            return "Crashed sessions"
        case _:
            return marker.name if marker else config.get("marker_id", "Marker")


def validate_guardrail(project: Project, config: GuardrailConfig) -> None:
    """Resolve the guardrail's columns and query against the sessions dataset without running
    them. Raises GuardrailConfigError or InvalidSearchQuery."""
    marker = resolve_marker(project, config)
    if config.get("treatment", "true").lower() == config.get("control", "false").lower():
        raise GuardrailConfigError("The flag-on and flag-off values must differ.")
    resolver = Sessions.get_resolver(SnubaParams(projects=[project]), _CONFIG)
    columns = [
        "release",
        flag_attribute(config["flag"]),
        *config.get("cohorts", list(DEFAULT_COHORTS)),
        SESSIONS_COLUMN,
        rate_column(config, marker),
    ]
    resolver.resolve_columns(columns)
    resolver.resolve_query(_query(config))


def _params(
    project: Project, environment: str | None, start: datetime, end: datetime
) -> SnubaParams:
    environments: list[Environment | None] = []
    if environment:
        env = Environment.objects.filter(
            organization_id=project.organization_id, name=environment
        ).get_or_none()
        if env is None:
            raise GuardrailConfigError(f"Environment {environment} doesn't exist.")
        environments = [env]
    return SnubaParams(
        start=start,
        end=end,
        projects=[project],
        organization=project.organization,
        environments=environments,
    )


def _query(config: GuardrailConfig) -> str:
    flag = flag_attribute(config["flag"])
    return " ".join(
        part for part in (f"has:{flag}", "has:release", config.get("query") or "") if part
    )


def fetch_comparisons(
    project: Project,
    config: GuardrailConfig,
    start: datetime,
    end: datetime,
    referrer: str = Referrer.SESSIONS_V2_FLAG_GUARDRAIL.value,
) -> list[Comparison]:
    """The flag-on and flag-off arms of each release, and of each release and cohort value, in
    the window. Each session is counted once, under its last value of the flag and the cohort
    attribute. Groups missing either arm are left out: the flag isn't rolling out there."""
    marker = resolve_marker(project, config)
    column = rate_column(config, marker)
    good = config["metric"] in GOOD_METRICS
    flag = flag_attribute(config["flag"])
    treatment = config.get("treatment", "true").lower()
    control = config.get("control", "false").lower()
    params = _params(project, config.get("environment"), start, end)
    query = _query(config)

    comparisons: list[Comparison] = []
    for cohort_key in [None, *config.get("cohorts", list(DEFAULT_COHORTS))]:
        group_by = ["release", flag, *([cohort_key] if cohort_key else [])]
        results = Sessions.run_table_query(
            params=params,
            query_string=query,
            selected_columns=[*group_by, SESSIONS_COLUMN, column],
            orderby=[f"-{SESSIONS_COLUMN}"],
            offset=0,
            limit=MAX_GROUPS,
            referrer=referrer,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        arms: dict[tuple[str, str | None], dict[str, Arm]] = {}
        for row in results.get("data", []):
            release = row.get("release")
            value = _flag_value(row.get(flag))
            sessions = _float(row.get(SESSIONS_COLUMN))
            if not release or value not in (treatment, control) or not sessions:
                continue
            cohort_value = None
            if cohort_key:
                raw = row.get(cohort_key)
                if raw in (None, ""):
                    continue
                cohort_value = str(raw)
            rate = _float(row.get(column))
            bad = (1 - rate) * sessions if good else rate * sessions
            assert value is not None
            arms.setdefault((str(release), cohort_value), {})[value] = Arm(sessions, bad)
        for (release, cohort_value), by_value in arms.items():
            if treatment in by_value and control in by_value:
                comparisons.append(
                    Comparison(
                        release=release,
                        cohort=(cohort_key, cohort_value)
                        if cohort_key and cohort_value is not None
                        else None,
                        treatment=by_value[treatment],
                        control=by_value[control],
                    )
                )
    return comparisons


def guarded_comparisons(
    comparisons: Sequence[Comparison], min_sessions: int, test: SequentialTest
) -> list[Comparison]:
    """The comparisons the detector evaluates: both arms with at least `min_sessions`.

    Per release, only one view of it is evaluated, so one bad cohort opens one issue:

    - when a cohort is significantly worse (by the sequential test), the cohorts of the
      attribute whose significant cohort has the highest z (by browser, say). Not the largest
      likelihood ratio: the mixture is tuned to excesses near tau, so it scores a far larger
      excess on fewer sessions lower than a small one on many. The other attributes' cohorts are left out: a country
      is worse only by the share of that browser in it;
    - otherwise the release as a whole.
    """
    enough = [
        c
        for c in comparisons
        if c.treatment.sessions >= min_sessions and c.control.sessions >= min_sessions
    ]
    leading: dict[str, tuple[float, str]] = {}
    for c in enough:
        if c.cohort is not None and test.is_significant(c):
            z = c.z or 0.0
            if c.release not in leading or z > leading[c.release][0]:
                leading[c.release] = (z, c.cohort[0])
    out = []
    for c in enough:
        lead = leading.get(c.release)
        if lead is None:
            if c.cohort is None:
                out.append(c)
        elif c.cohort is not None and c.cohort[0] == lead[1]:
            out.append(c)
    return out


# The detector.


@dataclass(frozen=True)
class GuardrailPacket:
    evaluated_at: datetime
    comparisons: Mapping[DetectorGroupKey, Comparison] = field(default_factory=dict)
    rate_name: str = ""
    test: SequentialTest = field(default_factory=SequentialTest)


def evaluate_guardrail(detector: Detector, now: datetime) -> GuardrailPacket:
    project = detector.project
    assert project is not None
    config = guardrail_config(detector)
    window = timedelta(seconds=int(config.get("time_window", DEFAULT_TIME_WINDOW)))
    min_sessions = int(config.get("min_sessions", DEFAULT_MIN_SESSIONS))
    test = SequentialTest.from_config(config)
    marker = resolve_marker(project, config)
    comparisons = guarded_comparisons(
        fetch_comparisons(project, config, now - window, now), min_sessions, test
    )
    return GuardrailPacket(
        evaluated_at=now,
        comparisons={c.key: c for c in comparisons},
        rate_name=rate_name(config, marker),
        test=test,
    )


def _percent(value: float) -> str:
    return f"{value:.1%}"


def describe(
    flag: str, name: str, comparison: Comparison, test: SequentialTest | None = None
) -> str:
    where = (
        f"{comparison.cohort[0]}={comparison.cohort[1]} in {comparison.release}"
        if comparison.cohort
        else comparison.release
    )
    z = comparison.z
    p = (test or SequentialTest()).p_value(comparison)
    significance = f"z {z:.1f}, p {p:.2g}" if z is not None and p is not None else "z n/a"
    return (
        f"{name} {_percent(comparison.treatment.bad_share)} with {flag} on against "
        f"{_percent(comparison.control.bad_share)} off for {where} "
        f"(+{comparison.excess * 100:.1f} pts, {significance}; "
        f"{comparison.treatment.sessions:.0f} vs {comparison.control.sessions:.0f} sessions)"
    )


class FlagGuardrailDetectorHandler(StatefulDetectorHandler[GuardrailPacket, float]):
    @property
    def group_type(self) -> type[GroupType]:
        from sentry.sessions_v2.grouptype import SessionHealthGroupType

        return SessionHealthGroupType

    @override
    def extract_dedupe_value(self, data_packet: DataPacket[GuardrailPacket]) -> int:
        return int(data_packet.packet.evaluated_at.timestamp())

    @override
    def extract_value(self, data_packet: DataPacket[GuardrailPacket]) -> DetectorGroupValues[float]:
        """Each evaluated comparison's guarded excess. An open group no longer evaluated (the
        rollout ended there, or a cohort of another attribute explains it now) is 0, so it
        resolves rather than staying open."""
        packet = data_packet.packet
        values = DetectorGroupValues(
            {key: packet.test.guarded_value(c) for key, c in packet.comparisons.items()}
        )
        for key in DetectorState.objects.filter(
            detector=self.detector, is_triggered=True
        ).values_list("detector_group_key", flat=True):
            if key and key not in values:
                values[key] = 0.0
        return values

    @override
    def create_occurrence(
        self,
        evaluation: DetectorEvaluation,
        data_packet: DataPacket[GuardrailPacket],
    ) -> tuple[DetectorOccurrence, EventData]:
        key = evaluation.data["group_key"]
        packet = data_packet.packet
        comparison = packet.comparisons[key]
        config = guardrail_config(self.detector)
        flag = config["flag"]
        description = describe(flag, packet.rate_name, comparison, packet.test)
        project = self.detector.project
        assert project is not None
        where = f"{comparison.cohort[0]}={comparison.cohort[1]}" if comparison.cohort else None
        evidence: list[IssueEvidence] = [
            IssueEvidence(name="Flag rollout", value=description, important=True),
            IssueEvidence(name="Flag", value=flag, important=False),
            IssueEvidence(name="Release", value=comparison.release, important=False),
            IssueEvidence(
                name="Rolled out to", value=_percent(comparison.rollout_share), important=False
            ),
        ]
        if where:
            evidence.append(IssueEvidence(name="Cohort", value=where, important=False))
        occurrence = DetectorOccurrence(
            issue_title=f"Flag rollout: {flag} worse when on" + (f" for {where}" if where else ""),
            subtitle=description,
            evidence_data={
                "kind": "flag_guardrail",
                "flag": flag,
                "metric": config["metric"],
                "rate_name": packet.rate_name,
                "release": comparison.release,
                "cohort": list(comparison.cohort) if comparison.cohort else None,
                "treatment": {
                    "value": config.get("treatment", "true"),
                    "sessions": comparison.treatment.sessions,
                    "bad_share": round(comparison.treatment.bad_share, 6),
                },
                "control": {
                    "value": config.get("control", "false"),
                    "sessions": comparison.control.sessions,
                    "bad_share": round(comparison.control.bad_share, 6),
                },
                "excess": round(comparison.excess, 6),
                "z_score": round(comparison.z or 0.0, 4),
                # Always valid: it holds however often the guardrail looks.
                "p_value": packet.test.p_value(comparison),
                "test": "msprt",
                "alpha": packet.test.alpha,
                "rollout_share": round(comparison.rollout_share, 4),
            },
            evidence_display=evidence,
            type=self.group_type,
            level="warning",
            culprit=f"{flag} in {comparison.release}",
            priority=evaluation.priority,
            detection_time=packet.evaluated_at,
        )
        tags: dict[str, str] = {
            "session_health.kind": "flag_guardrail",
            flag_attribute(flag): config.get("treatment", "true"),
        }
        if comparison.cohort:
            tags[comparison.cohort[0]] = comparison.cohort[1][:200]
        treatment: bool | str = {"true": True, "false": False}.get(
            config.get("treatment", "true").lower(), config.get("treatment", "true")
        )
        event_data: EventData = {
            "platform": project.platform or "other",
            "release": comparison.release,
            "tags": tags,
            # The flag as the event's flag, so the issue page's suspect flags and flag drawer
            # apply to it.
            "contexts": {"flags": {"values": [{"flag": flag, "result": treatment}]}},
        }
        if config.get("environment"):
            event_data["environment"] = config["environment"]
        return occurrence, event_data

    @staticmethod
    def on_complete(detector: Detector, evaluation: DetectorEvaluation) -> None:
        DetectorOutcome.ISSUE_PLATFORM.dispatch(detector, evaluation)
        if (
            isinstance(evaluation.result, IssueOccurrence)
            and evaluation.priority == DetectorPriorityLevel.HIGH
        ):
            maybe_roll_back(detector, evaluation.result)


def run_flag_guardrail(detector: Detector, now: datetime) -> GuardrailPacket | None:
    """Evaluate the guardrail and run it through the workflow engine. None when its config no
    longer resolves."""
    from sentry.workflow_engine.processors.detector import process_detectors

    try:
        packet = evaluate_guardrail(detector, now)
    except (GuardrailConfigError, InvalidSearchQuery) as error:
        logger.info(
            "sessions_v2.flag_guardrail.invalid",
            extra={"detector_id": detector.id, "error": str(error)},
        )
        metrics.incr("sessions_v2.flag_guardrail.invalid")
        return None
    process_detectors(DataPacket(source_id=str(detector.id), packet=packet), [detector])
    metrics.incr("sessions_v2.flag_guardrail.evaluated", amount=len(packet.comparisons))
    return packet


def is_due(detector: Detector, now: datetime) -> bool:
    """The scheduler runs every 5 minutes; a guardrail is read every twelfth of its window,
    between 5 minutes and an hour, spread by id."""
    window = int(guardrail_config(detector).get("time_window", DEFAULT_TIME_WINDOW))
    step = max(1, min(max(window // 12, 300), 3600) // 300)
    return (int(now.timestamp() // 300) - detector.id) % step == 0


# Rolling back: telling the flag provider.

RollbackProvider = Literal["launchdarkly", "unleash", "statsig", "generic"]
ROLLBACK_PROVIDERS: tuple[RollbackProvider, ...] = ("launchdarkly", "unleash", "statsig", "generic")


def generic_signing_secret(organization_id: int) -> str | None:
    """The organization's generic flag signing secret: the one its inbound generic audit-log
    hook checks, so the provider can check our call the same way."""
    from sentry.flags.models import FlagWebHookSigningSecretModel

    row = (
        FlagWebHookSigningSecretModel.objects.filter(
            organization_id=organization_id, provider="generic"
        )
        .order_by("-date_added")
        .first()
    )
    return row.secret if row else None


def rollback_request(
    rollback: FlagGuardrailRollback, flag: str, payload: Mapping[str, Any]
) -> tuple[str, dict[str, str], bytes]:
    """The method, headers and body the provider is called with."""
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    match rollback.provider:
        case "launchdarkly":
            # A flag trigger: the URL turns the flag off; the body is the change's comment.
            return "POST", headers, json.dumps({"comment": payload["reason"]}).encode()
        case "unleash":
            # The admin API's environment `off` endpoint, with an admin token.
            if rollback.token:
                headers["Authorization"] = rollback.token
            return "POST", headers, b""
        case "statsig":
            # The console API's gate `disable` endpoint.
            if rollback.token:
                headers["STATSIG-API-KEY"] = rollback.token
            return "PUT", headers, b""
        case _:
            secret = generic_signing_secret(rollback.organization_id)
            if secret:
                headers["X-Sentry-Signature"] = hmac.new(
                    secret.encode(), body, hashlib.sha256
                ).hexdigest()
            return "POST", headers, body


def call_rollback(
    rollback: FlagGuardrailRollback,
    flag: str,
    payload: Mapping[str, Any],
    group_key: str | None = None,
) -> int | None:
    """Call the provider and record what came of it. Returns the HTTP status, or None when the
    call failed."""
    from sentry.http import safe_urlopen

    method, headers, body = rollback_request(rollback, flag, payload)
    rollback.last_called_at = timezone.now()
    rollback.last_group_key = group_key
    try:
        response = safe_urlopen(
            rollback.url,
            method=method,
            data=body or None,
            headers=headers,
            timeout=ROLLBACK_TIMEOUT,
        )
    except Exception as error:
        # The URL is a credential: log the provider and the error's type only.
        logger.warning(
            "sessions_v2.flag_guardrail.rollback_failed",
            extra={"rollback_id": rollback.id, "provider": rollback.provider},
        )
        metrics.incr("sessions_v2.flag_guardrail.rollback", tags={"outcome": "error"})
        rollback.last_status = None
        rollback.last_error = type(error).__name__
        rollback.save(
            update_fields=["last_called_at", "last_group_key", "last_status", "last_error"]
        )
        return None
    ok = 200 <= response.status_code < 300
    metrics.incr(
        "sessions_v2.flag_guardrail.rollback",
        tags={"outcome": "ok" if ok else "rejected", "provider": rollback.provider},
    )
    rollback.last_status = response.status_code
    rollback.last_error = None if ok else f"HTTP {response.status_code}"
    rollback.save(update_fields=["last_called_at", "last_group_key", "last_status", "last_error"])
    return response.status_code


def rollback_payload(detector: Detector, occurrence: IssueOccurrence) -> dict[str, Any]:
    config = guardrail_config(detector)
    evidence = occurrence.evidence_data
    return {
        "action": "disable",
        "flag": config["flag"],
        "reason": f"Sentry flag rollout guardrail: {occurrence.subtitle}",
        "release": evidence.get("release"),
        "cohort": evidence.get("cohort"),
        "excess": evidence.get("excess"),
        "zScore": evidence.get("z_score"),
        "pValue": evidence.get("p_value"),
        "guardrailId": detector.id,
        "projectId": detector.project_id,
    }


def maybe_roll_back(detector: Detector, occurrence: IssueOccurrence) -> None:
    rollback = FlagGuardrailRollback.objects.filter(detector=detector, automatic=True).get_or_none()
    if rollback is None:
        return
    if rollback.last_called_at and timezone.now() - rollback.last_called_at < ROLLBACK_COOLDOWN:
        return
    call_rollback(
        rollback,
        guardrail_config(detector)["flag"],
        rollback_payload(detector, occurrence),
        group_key=str(occurrence.evidence_data.get("release") or ""),
    )


# The API's view of a guardrail.


class ArmResponse(TypedDict):
    value: str
    sessions: float
    badShare: float


class ComparisonResponse(TypedDict):
    release: str
    cohort: list[str] | None
    treatment: ArmResponse
    control: ArmResponse
    excess: float
    zScore: float | None
    pValue: float | None
    significant: bool
    rolloutShare: float
    enoughSessions: bool


def serialize_comparison(
    comparison: Comparison, config: GuardrailConfig, min_sessions: int, test: SequentialTest
) -> ComparisonResponse:
    z = comparison.z
    return {
        "release": comparison.release,
        "cohort": list(comparison.cohort) if comparison.cohort else None,
        "treatment": {
            "value": config.get("treatment", "true"),
            "sessions": comparison.treatment.sessions,
            "badShare": round(comparison.treatment.bad_share, 6),
        },
        "control": {
            "value": config.get("control", "false"),
            "sessions": comparison.control.sessions,
            "badShare": round(comparison.control.bad_share, 6),
        },
        "excess": round(comparison.excess, 6),
        "zScore": None if z is None else round(z, 4),
        "pValue": test.p_value(comparison),
        "significant": test.is_significant(comparison),
        "rolloutShare": round(comparison.rollout_share, 4),
        "enoughSessions": comparison.treatment.sessions >= min_sessions
        and comparison.control.sessions >= min_sessions,
    }


def compare_now(
    project: Project, config: GuardrailConfig, now: datetime
) -> tuple[str, list[ComparisonResponse]]:
    """Every comparison of the flag in the guardrail's window, worst first, for the flag's
    page: including those with too few sessions, marked so."""
    window = timedelta(seconds=int(config.get("time_window", DEFAULT_TIME_WINDOW)))
    min_sessions = int(config.get("min_sessions", DEFAULT_MIN_SESSIONS))
    test = SequentialTest.from_config(config)
    marker = resolve_marker(project, config)
    comparisons = fetch_comparisons(project, config, now - window, now)
    rows = [serialize_comparison(c, config, min_sessions, test) for c in comparisons]
    rows.sort(key=lambda row: (not row["significant"], -(row["zScore"] or 0.0)))
    return rate_name(config, marker), rows
