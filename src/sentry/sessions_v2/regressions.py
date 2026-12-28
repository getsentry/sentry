"""Session cohort regressions: what moved in a project's sessions over the last day.

For a project, and for each of its busiest releases, it compares the last 24 hours (the
window) with the 7 days before (the baseline):

- **marker**: each health marker's rate, the share of sessions it matches. Session markers use
  the sessions dataset's `marker_rate(<query>)`; conversation markers count the sessions with a
  matching classifier result (enrichment rows, by `session_id`). A marker that rose is drilled
  into by `os.name`, `browser.name`, `user.geo.country_code`, `mcp.client.name` and every
  `flags.*` key the sessions carry, to name the cohort driving it (`split`).
- **volume**: the number of sessions against the daily counts of the baseline (a z-score),
  with the user who accounts for most of a spike, if one does.
- **classifier**: each enabled binary classifier's `classifier_rate()` on the sessions dataset:
  the sessions it matched out of the sessions it looked at.

Changes past `RegressionThresholds.finding_*` are findings, one per marker across the project
and its releases: the most specific segment that explains the change (`dedupe_findings`).
Findings past `RegressionThresholds.case_*` are regressions. The session regression detector
(`sentry.sessions_v2.detector`) evaluates them nightly and owns the issues: one per project and
`finding_key`, updated while it holds and resolved when the cohort recovers.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Literal, TypedDict

from sentry_protos.snuba.v1.endpoint_trace_item_attributes_pb2 import (
    TraceItemAttributeNamesRequest,
)
from sentry_protos.snuba.v1.request_common_pb2 import PageToken
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey

from sentry.models.project import Project
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.sessions.classifiers import matched_and_classified_columns
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.marker_evaluation import (
    ENRICHMENT_SESSION_ID,
    MarkerSpec,
    applicable_markers,
    valid_markers,
)
from sentry.sessions_v2.models import HealthMarkerKind
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions
from sentry.telemetry_classifiers.definitions import (
    InvalidClassifierDefinition,
    resolve_classifier_definition,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.types import Dataset as ClassifierDataset
from sentry.telemetry_classifiers.types import (
    TelemetryClassifierOutputType,
    TelemetryClassifierStatus,
)
from sentry.utils.snuba_rpc import attribute_names_rpc

logger = logging.getLogger(__name__)

WINDOW = timedelta(days=1)
BASELINE_DAYS = 7
# Releases compared on their own, the most sessions first.
MAX_RELEASES = 10
# Split keys always tried, before the `flags.*` keys found on the sessions.
SPLIT_KEYS = ("browser.name", "os.name", "user.geo.country_code", "mcp.client.name")
MAX_FLAG_KEYS = 10
# How many keys a split names at most, e.g. flag × browser × country.
MAX_SPLIT_DEPTH = 3
VOLUME_METRIC = "count_unique(session.id)"
# Classifiers whose hits are good news: for them a drop is the regression.
POSITIVE_CLASSIFIER_ATTRIBUTES = frozenset({"user_praised_agent"})

_CONFIG = SearchResolverConfig(auto_fields=False, disable_aggregate_extrapolation=True)

FindingKind = Literal["marker", "volume", "classifier"]


@dataclass(frozen=True)
class RegressionThresholds:
    # Fewest sessions (conversations, for classifiers) in a window for a rate to count.
    min_sessions: int = 20
    # A rate change is a finding past both bars: an absolute change in share, and a z-score.
    finding_delta: float = 0.02
    finding_z: float = 2.0
    # A regression past these opens a case.
    case_delta: float = 0.05
    case_z: float = 3.0
    # Volume: findings and cases by z-score of the day's sessions against the baseline days.
    volume_finding_z: float = 3.0
    volume_case_z: float = 4.0
    # Fewest sessions a split's cohort needs.
    min_split_sessions: int = 5
    # A split value must account for at least this share of its parent's excess hits.
    split_share: float = 0.5


DEFAULT_THRESHOLDS = RegressionThresholds()


class SplitTerm(TypedDict):
    key: str
    value: str


class Finding(TypedDict):
    kind: FindingKind
    marker: str | None
    metric: str
    baseline: float
    current: float
    delta: float
    zScore: float | None
    split: list[SplitTerm]


class StoredFinding(Finding, total=False):
    markerId: str
    # The window's sessions (conversations, for classifiers) the rate is out of.
    sessions: float
    # Volume: the baseline days' and the window's sessions, oldest first.
    series: list[float]


@dataclass
class _Rate:
    hits: float = 0.0
    total: float = 0.0

    @property
    def rate(self) -> float:
        return self.hits / self.total if self.total else 0.0


@dataclass
class _Scope:
    """A project, or one release of it."""

    release: str | None
    findings: list[StoredFinding] = field(default_factory=list)

    def query(self) -> str:
        if self.release is None:
            return ""
        return build_escaped_term_filter("release", [self.release])


def two_proportion_z(current: _Rate, baseline: _Rate) -> float | None:
    """The z-score of the current share against the baseline share, pooled."""
    if not current.total or not baseline.total:
        return None
    pooled = (current.hits + baseline.hits) / (current.total + baseline.total)
    variance = pooled * (1 - pooled) * (1 / current.total + 1 / baseline.total)
    if variance <= 0:
        return None
    return (current.rate - baseline.rate) / math.sqrt(variance)


def volume_z(current: float, daily: Sequence[float]) -> float | None:
    """The z-score of today's count against the baseline days. The spread is at least the
    Poisson noise of the mean, so a flat baseline doesn't make every change infinite."""
    if not daily:
        return None
    mean = sum(daily) / len(daily)
    variance = sum((value - mean) ** 2 for value in daily) / len(daily)
    spread = max(math.sqrt(variance), math.sqrt(mean), 1.0)
    return (current - mean) / spread


def marker_rate_column(query: str) -> str:
    return f"marker_rate(`{query}`)"


def _and(*queries: str) -> str:
    return " ".join(query for query in queries if query)


def _params(project: Project, start: datetime, end: datetime) -> SnubaParams:
    return SnubaParams(start=start, end=end, projects=[project], organization=project.organization)


def _float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


class ProjectRegressions:
    """Computes one project's findings for a day. Each query is a method, so tests can follow
    them."""

    def __init__(
        self,
        project: Project,
        window_end: datetime,
        thresholds: RegressionThresholds = DEFAULT_THRESHOLDS,
    ) -> None:
        self.project = project
        self.window_end = window_end
        self.window_start = window_end - WINDOW
        self.baseline_start = self.window_start - timedelta(days=BASELINE_DAYS)
        self.thresholds = thresholds
        self.current_params = _params(project, self.window_start, self.window_end)
        self.baseline_params = _params(project, self.baseline_start, self.window_start)
        self._flag_keys: list[str] | None = None

    # Queries.

    def _session_rates(
        self, params: SnubaParams, markers: Sequence[MarkerSpec], by_release: bool, referrer: str
    ) -> dict[str | None, dict[str, _Rate]]:
        """Per release (or for the project, under None): the sessions, and each session
        marker's hits, keyed by marker id, with the sessions under ''."""
        columns = [VOLUME_METRIC, *(marker_rate_column(m.query) for m in markers)]
        results = Sessions.run_table_query(
            params=params,
            query_string="",
            selected_columns=(["release"] if by_release else []) + list(dict.fromkeys(columns)),
            orderby=[f"-{VOLUME_METRIC}"] if by_release else None,
            offset=0,
            limit=MAX_RELEASES * 5 if by_release else 1,
            referrer=referrer,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        out: dict[str | None, dict[str, _Rate]] = {}
        for row in results.get("data", []):
            release = row.get("release") or None if by_release else None
            if by_release and release is None:
                continue
            total = _float(row.get(VOLUME_METRIC))
            rates = {"": _Rate(total, total)}
            for marker in markers:
                rate = _float(row.get(marker_rate_column(marker.query)))
                rates[marker.id] = _Rate(rate * total, total)
            out[release] = rates
        return out

    def _enrichment_counts(
        self,
        params: SnubaParams,
        queries: Mapping[str, str],
        key: str,
        by_release: bool,
    ) -> dict[str | None, dict[str, float]]:
        """Per release (or for the project, under None): distinct `key`s of enrichment rows
        (classifier results) matching each query, keyed like `queries`, with all under ''."""
        if not queries:
            return {}
        columns = {name: f"count_unique_if(`{query}`,{key})" for name, query in queries.items()}
        total_column = f"count_unique({key})"
        results = EnrichmentAttributes.run_table_query(
            params=params,
            query_string=f"has:{key}",
            selected_columns=(["release"] if by_release else [])
            + list(dict.fromkeys([total_column, *columns.values()])),
            orderby=None,
            offset=0,
            limit=MAX_RELEASES * 5 if by_release else 1,
            referrer=Referrer.SESSIONS_V2_REGRESSIONS_CLASSIFIERS.value,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        out: dict[str | None, dict[str, float]] = {}
        for row in results.get("data", []):
            release = row.get("release") or None if by_release else None
            if by_release and release is None:
                continue
            counts = {"": _float(row.get(total_column))}
            for name, column in columns.items():
                counts[name] = _float(row.get(column))
            out[release] = counts
        return out

    def _split_rows(self, query: str, key: str, marker_query: str) -> list[tuple[str, _Rate]]:
        """The current window's sessions under `query`, grouped by `key`, with the marker's
        hits."""
        rate_column = marker_rate_column(marker_query)
        results = Sessions.run_table_query(
            params=self.current_params,
            query_string=_and(query, f"has:{key}"),
            selected_columns=[key, VOLUME_METRIC, rate_column],
            orderby=[f"-{VOLUME_METRIC}"],
            offset=0,
            limit=50,
            referrer=Referrer.SESSIONS_V2_REGRESSIONS_SPLITS.value,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        rows = []
        for row in results.get("data", []):
            value = row.get(key)
            if value in (None, ""):
                continue
            total = _float(row.get(VOLUME_METRIC))
            rows.append((str(value), _Rate(_float(row.get(rate_column)) * total, total)))
        return rows

    def _daily_volumes(self, query: str) -> list[float]:
        """Sessions in each of the baseline days."""
        volumes = []
        for day in range(BASELINE_DAYS):
            end = self.window_start - timedelta(days=day)
            results = Sessions.run_table_query(
                params=_params(self.project, end - WINDOW, end),
                query_string=query,
                selected_columns=[VOLUME_METRIC],
                orderby=None,
                offset=0,
                limit=1,
                referrer=Referrer.SESSIONS_V2_REGRESSIONS_VOLUME.value,
                config=_CONFIG,
                sampling_mode="HIGHEST_ACCURACY",
            )
            data = results.get("data", [])
            volumes.append(_float(data[0].get(VOLUME_METRIC)) if data else 0.0)
        return volumes

    def _top_user(self, query: str) -> tuple[str, float] | None:
        results = Sessions.run_table_query(
            params=self.current_params,
            query_string=_and(query, "has:user.id"),
            selected_columns=["user.id", VOLUME_METRIC],
            orderby=[f"-{VOLUME_METRIC}"],
            offset=0,
            limit=1,
            referrer=Referrer.SESSIONS_V2_REGRESSIONS_VOLUME.value,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        data = results.get("data", [])
        if not data or not data[0].get("user.id"):
            return None
        return str(data[0]["user.id"]), _float(data[0].get(VOLUME_METRIC))

    def flag_keys(self) -> list[str]:
        """The `flags.*` attributes on the project's sessions in the window."""
        if self._flag_keys is None:
            self._flag_keys = self._fetch_flag_keys()
        return self._flag_keys

    def _fetch_flag_keys(self) -> list[str]:
        meta = Sessions.get_resolver(self.current_params, _CONFIG).resolve_meta(
            referrer=Referrer.SESSIONS_V2_REGRESSIONS_SPLITS.value
        )
        try:
            response = attribute_names_rpc(
                TraceItemAttributeNamesRequest(
                    meta=meta,
                    limit=100,
                    page_token=PageToken(offset=0),
                    # Any type: SDKs send flags as booleans as well as strings.
                    type=AttributeKey.Type.TYPE_UNSPECIFIED,
                    value_substring_match="flags.",
                )
            )
        except Exception:
            logger.exception("sessions_v2.regressions.flag_keys_failed")
            return []
        keys = sorted(
            {
                attribute.name
                for attribute in response.attributes
                if attribute.name.startswith("flags.")
            }
        )
        return keys[:MAX_FLAG_KEYS]

    # Findings.

    def split(
        self, scope: _Scope, marker: MarkerSpec, current: _Rate, baseline_rate: float
    ) -> list[SplitTerm]:
        """The cohort driving a marker's rise: greedily, the value of a split key with the most
        hits above the baseline rate, as long as it is a strict part of its parent's sessions
        and holds at least `split_share` of the parent's excess hits."""
        # Keys the marker's query already filters on can't single out a cohort.
        keys = [key for key in [*self.flag_keys(), *SPLIT_KEYS] if key not in marker.query]
        terms: list[SplitTerm] = []
        query = scope.query()
        parent = current
        for _ in range(MAX_SPLIT_DEPTH):
            parent_excess = parent.hits - baseline_rate * parent.total
            if parent_excess <= 0:
                break
            best: tuple[float, str, str, _Rate] | None = None
            for key in keys:
                if any(term["key"] == key for term in terms):
                    continue
                for value, rate in self._split_rows(query, key, marker.query):
                    if rate.total < self.thresholds.min_split_sessions:
                        continue
                    # A value every session of the parent has doesn't single out a cohort.
                    if rate.total >= parent.total:
                        continue
                    excess = rate.hits - baseline_rate * rate.total
                    if excess < self.thresholds.split_share * parent_excess:
                        continue
                    if rate.rate <= parent.rate:
                        continue
                    if best is None or excess > best[0]:
                        best = (excess, key, value, rate)
            if best is None:
                break
            _, key, value, rate = best
            terms.append({"key": key, "value": value})
            query = _and(query, build_escaped_term_filter(key, [value]))
            parent = rate
        return terms

    def _rate_finding(
        self,
        kind: FindingKind,
        marker_id: str,
        name: str,
        metric: str,
        current: _Rate,
        baseline: _Rate,
    ) -> StoredFinding | None:
        thresholds = self.thresholds
        if current.total < thresholds.min_sessions or baseline.total < thresholds.min_sessions:
            return None
        delta = current.rate - baseline.rate
        z = two_proportion_z(current, baseline)
        if z is None or abs(delta) < thresholds.finding_delta or abs(z) < thresholds.finding_z:
            return None
        return {
            "kind": kind,
            "marker": name,
            "markerId": marker_id,
            "metric": metric,
            "baseline": round(baseline.rate, 4),
            "current": round(current.rate, 4),
            "delta": round(delta, 4),
            "zScore": _round(z, 2),
            "split": [],
            "sessions": current.total,
        }

    def is_case(self, finding: StoredFinding) -> bool:
        """Past the case thresholds, in the direction that is worse."""
        thresholds = self.thresholds
        if finding["kind"] == "volume":
            return (finding["zScore"] or 0.0) >= thresholds.volume_case_z
        worse, z = _worse(finding)
        return worse >= thresholds.case_delta and z >= thresholds.case_z

    def compute(self) -> list[_Scope]:
        """Every scope's findings. Queries nothing past the first when the project had no
        sessions in the window."""
        markers = valid_markers(
            self.current_params,
            applicable_markers(
                self.project.organization, [self.project.id], include_classifiers=False
            ),
        )
        session_markers = [m for m in markers if m.kind != HealthMarkerKind.CONVERSATION]
        conversation_markers = [m for m in markers if m.kind == HealthMarkerKind.CONVERSATION]

        current = self._session_rates(
            self.current_params,
            session_markers,
            False,
            Referrer.SESSIONS_V2_REGRESSIONS_MARKERS.value,
        ).get(None)
        if not current or not current[""].total:
            return []
        baseline = self._session_rates(
            self.baseline_params,
            session_markers,
            False,
            Referrer.SESSIONS_V2_REGRESSIONS_MARKERS.value,
        ).get(None) or {"": _Rate()}
        current_by_release = self._session_rates(
            self.current_params,
            session_markers,
            True,
            Referrer.SESSIONS_V2_REGRESSIONS_RELEASES.value,
        )
        baseline_by_release = self._session_rates(
            self.baseline_params,
            session_markers,
            True,
            Referrer.SESSIONS_V2_REGRESSIONS_RELEASES.value,
        )
        releases = [release for release in current_by_release if release][:MAX_RELEASES]

        scopes = [_Scope(None), *(_Scope(release) for release in releases)]
        current_rates: dict[str | None, dict[str, _Rate]] = {None: current, **current_by_release}

        def baseline_for(release: str | None, marker_id: str) -> _Rate:
            # A release with too few baseline sessions (a new one) is compared with the
            # whole project's baseline.
            own = baseline_by_release.get(release) if release else baseline
            if own and own[""].total >= self.thresholds.min_sessions:
                return own.get(marker_id, _Rate())
            return baseline.get(marker_id, _Rate())

        # Session markers.
        for scope in scopes:
            rates = current_rates.get(scope.release) or {}
            for marker in session_markers:
                base = baseline_for(scope.release, marker.id)
                rate = rates.get(marker.id, _Rate())
                finding = self._rate_finding(
                    "marker",
                    marker.id,
                    marker.name,
                    marker_rate_column(marker.query),
                    rate,
                    base,
                )
                if finding is None:
                    continue
                if finding["delta"] > 0:
                    finding["split"] = self.split(scope, marker, rate, base.rate)
                scope.findings.append(finding)

        # Conversation markers: sessions with a matching classifier result, over all sessions.
        if conversation_markers:
            queries = {m.id: m.query for m in conversation_markers}
            hits_now = self._conversation_hits(self.current_params, queries)
            hits_before = self._conversation_hits(self.baseline_params, queries)
            for scope in scopes:
                sessions_now = (current_rates.get(scope.release) or {"": _Rate()})[""].total
                own_baseline = baseline_by_release.get(scope.release) if scope.release else None
                base_release = (
                    scope.release
                    if own_baseline and own_baseline[""].total >= self.thresholds.min_sessions
                    else None
                )
                base_sessions = baseline_for(scope.release, "").total
                for marker in conversation_markers:
                    finding = self._rate_finding(
                        "marker",
                        marker.id,
                        marker.name,
                        f"count_unique_if(`{marker.query}`,{ENRICHMENT_SESSION_ID})"
                        f" / {VOLUME_METRIC}",
                        _Rate(hits_now.get(scope.release, {}).get(marker.id, 0.0), sessions_now),
                        _Rate(hits_before.get(base_release, {}).get(marker.id, 0.0), base_sessions),
                    )
                    if finding is not None:
                        scope.findings.append(finding)

        self._classifier_findings(scopes)
        self._volume_finding(scopes[0])
        dedupe_findings(scopes, self.thresholds.split_share)
        return scopes

    def _conversation_hits(
        self, params: SnubaParams, queries: Mapping[str, str]
    ) -> dict[str | None, dict[str, float]]:
        try:
            project = self._enrichment_counts(params, queries, ENRICHMENT_SESSION_ID, False)
            by_release = self._enrichment_counts(params, queries, ENRICHMENT_SESSION_ID, True)
        except Exception:
            logger.exception("sessions_v2.regressions.conversation_markers_failed")
            return {}
        return {**by_release, None: project.get(None, {})}

    def classifiers(self) -> list[tuple[str, str]]:
        """(result attribute, name) of the project's enabled binary conversation classifiers."""
        out = []
        for classifier in TelemetryClassifier.objects.filter(
            project_id=self.project.id,
            status=TelemetryClassifierStatus.ENABLED,
            dataset=ClassifierDataset.CONVERSATION,
        ).order_by("id"):
            try:
                definition = resolve_classifier_definition(classifier)
            except InvalidClassifierDefinition:
                continue
            if (
                definition.output_type != TelemetryClassifierOutputType.BINARY
                or definition.binary_threshold is None
            ):
                continue
            out.append((classifier.result_attribute, classifier.name))
        return out

    def _classifier_rates(
        self, params: SnubaParams, attributes: Sequence[str], by_release: bool
    ) -> dict[str | None, dict[str, _Rate]]:
        """Per release (or for the project, under None): each classifier's `classifier_rate()`
        as the sessions it matched out of the sessions it looked at, keyed by result attribute.

        The verdicts are rows of the sessions dataset, so this is the same definition the
        Sessions page, marker alerts and SLOs read; a session the classifier never looked at
        (no conversation) is in neither count."""
        columns = {
            attribute: columns
            for attribute in attributes
            if (columns := matched_and_classified_columns(f"classifier_rate({attribute})"))
        }
        if not columns:
            return {}
        selected = [column for pair in columns.values() for column in pair]
        results = Sessions.run_table_query(
            params=params,
            query_string="has:classifier.name",
            selected_columns=(["release"] if by_release else []) + list(dict.fromkeys(selected)),
            orderby=None,
            offset=0,
            limit=MAX_RELEASES * 5 if by_release else 1,
            referrer=Referrer.SESSIONS_V2_REGRESSIONS_CLASSIFIERS.value,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        out: dict[str | None, dict[str, _Rate]] = {}
        for row in results.get("data", []):
            release = row.get("release") or None if by_release else None
            if by_release and release is None:
                continue
            out[release] = {
                attribute: _Rate(_float(row.get(matched)), _float(row.get(classified)))
                for attribute, (matched, classified) in columns.items()
            }
        return out

    def _classifier_findings(self, scopes: Sequence[_Scope]) -> None:
        classifiers = self.classifiers()
        if not classifiers:
            return
        attributes = [attribute for attribute, _ in classifiers]
        try:
            now = {
                **self._classifier_rates(self.current_params, attributes, True),
                None: self._classifier_rates(self.current_params, attributes, False).get(None, {}),
            }
            before = {
                **self._classifier_rates(self.baseline_params, attributes, True),
                None: self._classifier_rates(self.baseline_params, attributes, False).get(None, {}),
            }
        except Exception:
            logger.exception("sessions_v2.regressions.classifiers_failed")
            return
        for scope in scopes:
            rates_now = now.get(scope.release, {})
            for attribute, name in classifiers:
                base = before.get(scope.release, {}).get(attribute, _Rate())
                if base.total < self.thresholds.min_sessions:
                    # A release the classifier saw too little of last week (a new one) is
                    # compared with the whole project's baseline.
                    base = before.get(None, {}).get(attribute, _Rate())
                finding = self._rate_finding(
                    "classifier",
                    f"classifier:{attribute}",
                    name,
                    f"classifier_rate({attribute})",
                    rates_now.get(attribute, _Rate()),
                    base,
                )
                if finding is not None:
                    scope.findings.append(finding)

    def _volume_finding(self, scope: _Scope) -> None:
        current = self._session_rates(
            self.current_params, [], False, Referrer.SESSIONS_V2_REGRESSIONS_VOLUME.value
        ).get(None)
        current_total = current[""].total if current else 0.0
        daily = self._daily_volumes(scope.query())
        if not any(daily):
            # A project new this week has nothing to compare with.
            return
        z = volume_z(current_total, daily)
        mean = sum(daily) / len(daily) if daily else 0.0
        if z is None or abs(z) < self.thresholds.volume_finding_z:
            return
        if max(current_total, mean) < self.thresholds.min_sessions:
            return
        split: list[SplitTerm] = []
        if z > 0:
            # One user behind most of a spike (a client in a loop) is the story.
            top = self._top_user(scope.query())
            if top is not None and top[1] >= self.thresholds.split_share * (current_total - mean):
                split = [{"key": "user.id", "value": top[0]}]
        scope.findings.append(
            {
                "kind": "volume",
                "marker": None,
                "markerId": "volume",
                "metric": VOLUME_METRIC,
                "baseline": round(mean, 2),
                "current": current_total,
                "delta": round(current_total - mean, 2),
                "zScore": _round(z, 2),
                "split": split,
                "sessions": current_total,
                # Oldest day first, the window last.
                "series": [*reversed(daily), current_total],
            }
        )


def _excess(finding: StoredFinding) -> float:
    """The finding's change in absolute terms: extra hits for a rate, extra sessions for
    volume. Signed like `delta`."""
    if finding["kind"] == "volume":
        return finding["delta"]
    return finding["delta"] * finding.get("sessions", 0.0)


def dedupe_findings(scopes: Sequence[_Scope], explain_share: float) -> None:
    """Keeps one finding per `finding_key` across the project and its releases, in place.

    The project and each release are overlapping segments, so a rollout's regression shows
    up in both. The most specific segment that explains the change is kept: the release whose
    change accounts for at least `explain_share` of the project's (most first), or, when no
    release does, the project. Without a project-wide finding, the release with the largest
    change is kept."""
    by_key: dict[str, list[tuple[_Scope, StoredFinding]]] = {}
    for scope in scopes:
        for finding in scope.findings:
            by_key.setdefault(finding_key(finding), []).append((scope, finding))

    keep: set[int] = set()
    for found in by_key.values():
        project_wide = next((f for s, f in found if s.release is None), None)
        releases = sorted(
            ((s, f) for s, f in found if s.release is not None),
            key=lambda pair: abs(_excess(pair[1])),
            reverse=True,
        )
        chosen: StoredFinding | None = None
        if project_wide is None:
            chosen = releases[0][1] if releases else None
        else:
            total = _excess(project_wide)
            for _, finding in releases:
                # Same direction, and most of the project's change.
                if _excess(finding) * total > 0 and abs(_excess(finding)) >= explain_share * abs(
                    total
                ):
                    chosen = finding
                    break
            chosen = chosen or project_wide
        if chosen is not None:
            keep.add(id(chosen))

    for scope in scopes:
        scope.findings = [finding for finding in scope.findings if id(finding) in keep]


def _worse(finding: StoredFinding) -> tuple[float, float]:
    """The change and its z-score, positive when it is worse: a rise for markers, volume and
    most classifiers, a drop for classifiers whose hits are good news."""
    worse, z = finding["delta"], finding["zScore"] or 0.0
    if (
        finding["kind"] == "classifier"
        and finding.get("markerId", "").removeprefix("classifier:")
        in POSITIVE_CLASSIFIER_ATTRIBUTES
    ):
        worse, z = -worse, -z
    return worse, z


def finding_key(finding: StoredFinding) -> str:
    """What a finding is about, the same every night whatever the release or cohort: its kind
    and marker. The detector's group key, so one issue per project and key."""
    return f"{finding['kind']}:{finding.get('markerId') or finding['metric']}"


@dataclass(frozen=True)
class Regression:
    """A finding past the case thresholds, in the segment that explains it."""

    release: str | None
    finding: StoredFinding

    @property
    def key(self) -> str:
        return finding_key(self.finding)


@dataclass(frozen=True)
class ProjectEvaluation:
    """One night of a project, by `finding_key`: the regressions past the case thresholds, and
    the keys whose finding is still worse than the baseline (past the finding thresholds, in
    the worse direction), whose open issue isn't recovered yet."""

    window_end: datetime
    regressions: dict[str, Regression]
    holding: frozenset[str]


def evaluate_project(
    project: Project,
    window_end: datetime,
    thresholds: RegressionThresholds = DEFAULT_THRESHOLDS,
) -> ProjectEvaluation:
    computer = ProjectRegressions(project, window_end, thresholds)
    regressions: dict[str, Regression] = {}
    holding: set[str] = set()
    for scope in computer.compute():
        for finding in scope.findings:
            regression = Regression(scope.release, finding)
            if _worse(finding)[0] > 0:
                holding.add(regression.key)
            if computer.is_case(finding):
                regressions[regression.key] = regression
    return ProjectEvaluation(window_end, regressions, frozenset(holding))


def thresholds_with(**overrides: Any) -> RegressionThresholds:
    return replace(DEFAULT_THRESHOLDS, **{k: v for k, v in overrides.items() if v is not None})
