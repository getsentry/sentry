"""Evaluating health markers: which sessions each marker matches.

A marker is a saved query. A session-kind marker matches a session when any of the session's
rows matches its query (the `sessions` dataset). A conversation-kind marker runs over classifier
results (enrichment attribute rows) and matches the session in the rows' `session_id`.

Besides the platform defaults and the organization's saved markers, every enabled binary
classifier of a project acts as a session marker with the id `classifier:<attribute>` and the
query `classifier.<attribute>:true`: a classifier's verdict is a row of the session it is about
(`sentry.telemetry_classifiers.sessions`). So a session's classifier hits show up in its markers,
the Health rail rates them, and they count per user, whether or not anyone saved a marker.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.health_markers import DEFAULT_HEALTH_MARKERS
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions
from sentry.telemetry_classifiers.definitions import (
    InvalidClassifierDefinition,
    resolve_classifier_definition,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.sessions import POSITIVE_CLASSIFIERS, verdict_attribute
from sentry.telemetry_classifiers.types import Dataset as ClassifierDataset
from sentry.telemetry_classifiers.types import (
    TelemetryClassifierOutputType,
    TelemetryClassifierStatus,
)

logger = logging.getLogger(__name__)

CLASSIFIER_MARKER_PREFIX = "classifier:"
# The enrichment rows' column holding the session a classified conversation happened in.
ENRICHMENT_SESSION_ID = "sentry.session_id"

_CONFIG = SearchResolverConfig(auto_fields=False, disable_aggregate_extrapolation=True)


@dataclass(frozen=True)
class MarkerSpec:
    """A marker to evaluate: a default, a saved marker or a classifier."""

    id: str
    name: str
    query: str
    kind: str
    # Saved markers and classifiers of one project only mark that project's sessions.
    project_id: int | None = None

    def applies_to(self, project_id: int | None) -> bool:
        return self.project_id is None or self.project_id == project_id


def classifier_marker_query(result_attribute: str) -> str:
    """The sessions a classifier matched: the verdict was decided against its threshold when it
    was written."""
    return f"{verdict_attribute(result_attribute)}:true"


def classifier_markers(project_ids: Sequence[int]) -> list[MarkerSpec]:
    classifiers = TelemetryClassifier.objects.filter(
        project_id__in=project_ids,
        status=TelemetryClassifierStatus.ENABLED,
        dataset=ClassifierDataset.CONVERSATION,
    ).order_by("id")
    markers: dict[str, MarkerSpec] = {}
    for classifier in classifiers:
        try:
            definition = resolve_classifier_definition(classifier)
        except InvalidClassifierDefinition:
            continue
        if (
            definition.output_type != TelemetryClassifierOutputType.BINARY
            or definition.binary_threshold is None
            # A match that's good news doesn't mark a session as unhealthy.
            or definition.key in POSITIVE_CLASSIFIERS
        ):
            continue
        marker_id = f"{CLASSIFIER_MARKER_PREFIX}{classifier.result_attribute}"
        if marker_id in markers:
            # The same attribute in several projects is one marker: its query only matches the
            # verdicts of projects that have the classifier.
            markers[marker_id] = replace(markers[marker_id], project_id=None)
            continue
        markers[marker_id] = MarkerSpec(
            id=marker_id,
            name=classifier.name,
            query=classifier_marker_query(classifier.result_attribute),
            kind=HealthMarkerKind.SESSION,
            project_id=classifier.project_id,
        )
    return list(markers.values())


def applicable_markers(
    organization: Organization, project_ids: Sequence[int], include_classifiers: bool = True
) -> list[MarkerSpec]:
    """The markers that apply to these projects: the defaults, the organization-wide markers and
    those of these projects, then (optionally) the projects' classifiers."""
    markers = [
        MarkerSpec(id=marker.id, name=marker.name, query=marker.query, kind=marker.kind.value)
        for marker in DEFAULT_HEALTH_MARKERS
    ]
    saved = HealthMarker.objects.filter(organization_id=organization.id).order_by(
        "date_added", "id"
    )
    for marker in saved:
        if marker.project_id is not None and marker.project_id not in project_ids:
            continue
        markers.append(
            MarkerSpec(
                id=str(marker.id),
                name=marker.name,
                query=marker.query,
                kind=marker.kind,
                project_id=marker.project_id,
            )
        )
    if include_classifiers:
        markers.extend(classifier_markers(project_ids))
    return markers


def valid_markers(snuba_params: SnubaParams, markers: Iterable[MarkerSpec]) -> list[MarkerSpec]:
    """The markers whose query resolves against their dataset. A marker saved before its
    attribute existed, or edited into something invalid, is skipped rather than failing every
    other marker's query."""
    session_resolver = Sessions.get_resolver(snuba_params, _CONFIG)
    enrichment_resolver = EnrichmentAttributes.get_resolver(snuba_params, _CONFIG)
    out = []
    for marker in markers:
        # Queries go inside a backticked function argument.
        if "`" in marker.query or not marker.query.strip():
            continue
        resolver = (
            enrichment_resolver
            if marker.kind == HealthMarkerKind.CONVERSATION
            else session_resolver
        )
        try:
            resolver.resolve_query(marker.query)
        except InvalidSearchQuery:
            logger.info(
                "sessions_v2.marker_query_invalid",
                extra={"marker_id": marker.id, "kind": marker.kind},
            )
            continue
        out.append(marker)
    return out


def session_marker_column(marker: MarkerSpec) -> str:
    return f"count_unique_if(`{marker.query}`,session.id)"


def conversation_marker_column(marker: MarkerSpec) -> str:
    return f"count_unique_if(`{marker.query}`,{ENRICHMENT_SESSION_ID})"


def _normalize(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def fetch_session_marker_hits(
    snuba_params: SnubaParams,
    session_ids: Sequence[str],
    session_projects: dict[str, int | None],
) -> dict[str, list[str]]:
    """The ids of the markers each session matched, in the markers' order.

    `session_projects` is each session's project, so a project's markers only mark its own
    sessions. One query over session rows evaluates every session marker; one over enrichment
    rows (classifier results) every conversation marker. Either failing leaves its markers out.
    """
    organization = snuba_params.organization
    if not session_ids or organization is None:
        return {}
    markers = valid_markers(
        snuba_params, applicable_markers(organization, snuba_params.project_ids)
    )
    session_markers = [m for m in markers if m.kind != HealthMarkerKind.CONVERSATION]
    conversation_markers = [m for m in markers if m.kind == HealthMarkerKind.CONVERSATION]

    matched: dict[str, set[str]] = defaultdict(set)
    if session_markers:
        columns = {m.id: session_marker_column(m) for m in session_markers}
        try:
            results = Sessions.run_table_query(
                params=snuba_params,
                query_string=build_escaped_term_filter("session.id", list(session_ids)),
                selected_columns=["session.id", *dict.fromkeys(columns.values())],
                orderby=None,
                offset=0,
                limit=len(session_ids),
                referrer=Referrer.API_SESSIONS_V2_LIST_MARKERS.value,
                config=_CONFIG,
                sampling_mode="HIGHEST_ACCURACY",
            )
        except Exception:
            logger.exception("sessions_v2.session_markers_failed")
        else:
            for row in results.get("data", []):
                session_id = _normalize(row.get("session.id"))
                if session_id is None:
                    continue
                for marker in session_markers:
                    if (row.get(columns[marker.id]) or 0) > 0:
                        matched[session_id].add(marker.id)

    if conversation_markers:
        columns = {m.id: conversation_marker_column(m) for m in conversation_markers}
        try:
            results = EnrichmentAttributes.run_table_query(
                params=snuba_params,
                query_string=build_escaped_term_filter(ENRICHMENT_SESSION_ID, list(session_ids)),
                selected_columns=[ENRICHMENT_SESSION_ID, *dict.fromkeys(columns.values())],
                orderby=None,
                offset=0,
                limit=len(session_ids),
                referrer=Referrer.API_SESSIONS_V2_LIST_CONVERSATION_MARKERS.value,
                config=_CONFIG,
                sampling_mode="HIGHEST_ACCURACY",
            )
        except Exception:
            logger.exception("sessions_v2.conversation_markers_failed")
        else:
            for row in results.get("data", []):
                session_id = _normalize(row.get(ENRICHMENT_SESSION_ID))
                if session_id is None:
                    continue
                for marker in conversation_markers:
                    if (row.get(columns[marker.id]) or 0) > 0:
                        matched[session_id].add(marker.id)

    return {
        session_id: [
            marker.id
            for marker in markers
            if marker.id in matched.get(session_id, ())
            and marker.applies_to(session_projects.get(session_id))
        ]
        for session_id in session_ids
    }
