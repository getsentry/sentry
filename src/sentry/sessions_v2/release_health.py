"""Release health from sessions v2's per-session rows, for the Releases pages.

For each release of each project it reads, over the page's range:

- sessions and users, and the healthy and crash-free rates of sessions and users, from the
  session rows (`healthy_rate()`, `crash_free_rate()`, ...; each session counted once, by its
  last release);
- every health marker's rate: session markers as the share of sessions with a matching row
  (`marker_rate(<query>)`), conversation markers as the share of sessions with a matching
  classifier result (enrichment rows);
- every enabled binary conversation classifier's `classifier_rate(<attribute>)`: of the
  release's sessions the classifier looked at, the share it matched. Verdicts are rows of the
  session they are about, so this is the definition the Sessions page and the regression detector
  read;
- the same numbers for the release before it in the project, over the same range, so the page
  can say what changed.

`fetch_release_adoption` adds the release's sessions, users and share of the project's sessions
over time. Detector issues and the per-attribute breakdown are read by the page through the issue
search and the sessions dataset.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, TypedDict

from django.db import connections, router

from sentry.exceptions import InvalidSearchQuery
from sentry.models.release import Release
from sentry.models.releases.release_project import ReleaseProject
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.sessions.classifiers import matched_and_classified_columns
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.marker_evaluation import (
    CLASSIFIER_MARKER_PREFIX,
    ENRICHMENT_SESSION_ID,
    MarkerSpec,
    applicable_markers,
    valid_markers,
)
from sentry.sessions_v2.models import HealthMarkerKind
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import Sessions

logger = logging.getLogger(__name__)

SESSIONS = "count_unique(session.id)"
USERS = "count_unique(user.id)"
HEALTHY_RATE = "healthy_rate()"
CRASH_FREE_RATE = "crash_free_rate()"
HEALTHY_USER_RATE = "healthy_user_rate()"
CRASH_FREE_USER_RATE = "crash_free_user_rate()"

# Releases read at once: a page of the releases list, with the release before each.
MAX_RELEASES = 100

_CONFIG = SearchResolverConfig(auto_fields=False, disable_aggregate_extrapolation=True)


class MarkerRate(TypedDict):
    id: str
    name: str
    kind: str
    # The share of the release's sessions the marker matched.
    rate: float | None


class ClassifierRate(TypedDict):
    attribute: str
    name: str
    # Of the release's sessions the classifier looked at, the share it matched.
    rate: float | None
    # The sessions it looked at.
    sessions: int


class ReleaseHealthNumbers(TypedDict):
    release: str
    projectId: int
    sessions: int
    users: int
    healthyRate: float | None
    crashFreeRate: float | None
    healthyUserRate: float | None
    crashFreeUserRate: float | None
    markers: list[MarkerRate]
    classifiers: list[ClassifierRate]


class ReleaseHealthRow(ReleaseHealthNumbers):
    # The release before this one in the project, over the same range; None when there is none.
    previous: ReleaseHealthNumbers | None


class AdoptionPoint(TypedDict):
    timestamp: int
    sessions: int
    users: int
    # Every session of the selected projects in the bucket, of any release.
    projectSessions: int
    # The release's share of them.
    adoption: float | None


def _rate(value: Any) -> float | None:
    if value is None:
        return None
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(rate) else rate


def _int(value: Any) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _project_id(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def marker_rate_column(marker: MarkerSpec) -> str:
    return f"marker_rate(`{marker.query}`)"


def previous_releases(
    organization_id: int, pairs: Iterable[tuple[int, str]]
) -> dict[tuple[int, str], str]:
    """The release before each (project, release) in that project, by release date: when it was
    finalized, else when it was created. Releases that don't exist are left out.

    One query for every pair, however many: each pair's release date, then the newest
    release of its project before it (a LATERAL join, so each lookup is one index range
    scan of the project's releases, as the query per pair was)."""
    pairs = list(dict.fromkeys(pairs))
    if not pairs:
        return {}
    release_table = Release._meta.db_table
    release_project_table = ReleaseProject._meta.db_table
    values = ", ".join(["(%s::bigint, %s::text)"] * len(pairs))
    sql = f"""
        SELECT pair.project_id, pair.version, previous.version
        FROM (VALUES {values}) AS pair (project_id, version)
        JOIN {release_table} current
            ON current.organization_id = %s AND current.version = pair.version
        CROSS JOIN LATERAL (
            SELECT r.version
            FROM {release_project_table} rp
            JOIN {release_table} r ON r.id = rp.release_id
            WHERE rp.project_id = pair.project_id
                AND COALESCE(r.date_released, r.date_added)
                    < COALESCE(current.date_released, current.date_added)
            ORDER BY COALESCE(r.date_released, r.date_added) DESC, rp.release_id DESC
            LIMIT 1
        ) previous
    """
    params: list[Any] = [value for pair in pairs for value in pair]
    params.append(organization_id)
    with connections[router.db_for_read(ReleaseProject)].cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()
    return {(int(project_id), version): previous for project_id, version, previous in rows}


def classifier_columns(marker: MarkerSpec) -> tuple[str, str] | None:
    """The sessions a classifier marker's classifier matched and looked at, as columns."""
    attribute = marker.id.removeprefix(CLASSIFIER_MARKER_PREFIX)
    return matched_and_classified_columns(f"classifier_rate({attribute})")


def _session_numbers(
    params: SnubaParams,
    releases: Sequence[str],
    markers: Sequence[MarkerSpec],
    classifiers: Sequence[MarkerSpec],
) -> dict[tuple[int, str], dict[str, Any]]:
    """The session rows' numbers per (project, release)."""
    marker_columns = [marker_rate_column(marker) for marker in markers]
    for classifier in classifiers:
        marker_columns.extend(classifier_columns(classifier) or ())
    columns = [
        "project.id",
        "release",
        SESSIONS,
        USERS,
        HEALTHY_RATE,
        CRASH_FREE_RATE,
        HEALTHY_USER_RATE,
        CRASH_FREE_USER_RATE,
        *marker_columns,
    ]
    results = Sessions.run_table_query(
        params=params,
        query_string=build_escaped_term_filter("release", list(releases)),
        selected_columns=list(dict.fromkeys(columns)),
        orderby=[f"-{SESSIONS}"],
        offset=0,
        limit=len(releases) * max(len(params.project_ids), 1),
        referrer=Referrer.API_SESSIONS_V2_RELEASE_HEALTH.value,
        config=_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    out: dict[tuple[int, str], dict[str, Any]] = {}
    for row in results.get("data", []):
        project_id = _project_id(row.get("project.id"))
        release = row.get("release")
        if project_id is None or not release:
            continue
        out[(project_id, str(release))] = row
    return out


def _enrichment_counts(
    params: SnubaParams,
    releases: Sequence[str],
    queries: Mapping[str, str],
    key: str,
    referrer: str,
) -> dict[tuple[int, str], dict[str, int]]:
    """Distinct `key`s of the enrichment rows (classifier results) per (project, release): all of
    them under '', and those matching each query under its name. Empty when the read fails, so
    the session numbers still show."""
    if not queries:
        return {}
    total = f"count_unique({key})"
    columns = {name: f"count_unique_if(`{query}`,{key})" for name, query in queries.items()}
    try:
        results = EnrichmentAttributes.run_table_query(
            params=params,
            query_string=f"has:{key} {build_escaped_term_filter('release', list(releases))}",
            selected_columns=list(
                dict.fromkeys(["project.id", "release", total, *columns.values()])
            ),
            orderby=None,
            offset=0,
            limit=len(releases) * max(len(params.project_ids), 1),
            referrer=referrer,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
    except InvalidSearchQuery:
        raise
    except Exception:
        logger.exception("sessions_v2.release_health.enrichment_failed", extra={"key": key})
        return {}
    out: dict[tuple[int, str], dict[str, int]] = {}
    for row in results.get("data", []):
        project_id = _project_id(row.get("project.id"))
        release = row.get("release")
        if project_id is None or not release:
            continue
        counts = {"": _int(row.get(total))}
        for name, column in columns.items():
            counts[name] = _int(row.get(column))
        out[(project_id, str(release))] = counts
    return out


def _share(hits: int, total: int) -> float | None:
    return hits / total if total else None


def fetch_release_health(
    params: SnubaParams, releases: Sequence[str], compare: bool = True
) -> list[ReleaseHealthRow]:
    """Each release's numbers in each selected project with sessions in range, the release with
    the most sessions first. With `compare`, each row carries the release before it."""
    organization = params.organization
    assert organization is not None
    releases = list(dict.fromkeys(release for release in releases if release))[:MAX_RELEASES]
    if not releases or not params.project_ids:
        return []

    markers = valid_markers(params, applicable_markers(organization, params.project_ids))
    classifiers = [
        m for m in markers if m.id.startswith(CLASSIFIER_MARKER_PREFIX) and classifier_columns(m)
    ]
    session_markers = [
        m
        for m in markers
        if m.kind != HealthMarkerKind.CONVERSATION and not m.id.startswith(CLASSIFIER_MARKER_PREFIX)
    ]
    conversation_markers = [
        m
        for m in markers
        if m.kind == HealthMarkerKind.CONVERSATION and not m.id.startswith(CLASSIFIER_MARKER_PREFIX)
    ]

    current = _session_numbers(params, releases, session_markers, classifiers)
    previous: dict[tuple[int, str], str] = {}
    if compare and current:
        previous = previous_releases(organization.id, current.keys())
    previous_only = sorted(set(previous.values()) - set(releases))
    numbers = dict(current)
    if previous_only:
        numbers.update(_session_numbers(params, previous_only, session_markers, classifiers))

    read = sorted({release for _, release in numbers})
    marker_hits = _enrichment_counts(
        params,
        read,
        {m.id: m.query for m in conversation_markers},
        ENRICHMENT_SESSION_ID,
        Referrer.API_SESSIONS_V2_RELEASE_HEALTH_MARKERS.value,
    )

    def numbers_for(key: tuple[int, str]) -> ReleaseHealthNumbers | None:
        row = numbers.get(key)
        if row is None:
            return None
        project_id, release = key
        sessions = _int(row.get(SESSIONS))
        marker_rates: list[MarkerRate] = []
        conversation_counts = marker_hits.get(key, {})
        for marker in [*session_markers, *conversation_markers]:
            if not marker.applies_to(project_id):
                continue
            if marker.kind == HealthMarkerKind.CONVERSATION:
                rate = _share(conversation_counts.get(marker.id, 0), sessions)
            else:
                rate = _rate(row.get(marker_rate_column(marker)))
            marker_rates.append(
                {"id": marker.id, "name": marker.name, "kind": marker.kind, "rate": rate}
            )
        classifier_rates: list[ClassifierRate] = []
        for classifier in classifiers:
            columns = classifier_columns(classifier)
            if columns is None or not classifier.applies_to(project_id):
                continue
            matched, looked_at = (_int(row.get(column)) for column in columns)
            classifier_rates.append(
                {
                    "attribute": classifier.id.removeprefix(CLASSIFIER_MARKER_PREFIX),
                    "name": classifier.name,
                    "rate": _share(matched, looked_at),
                    "sessions": looked_at,
                }
            )
        return {
            "release": release,
            "projectId": project_id,
            "sessions": sessions,
            "users": _int(row.get(USERS)),
            "healthyRate": _rate(row.get(HEALTHY_RATE)),
            "crashFreeRate": _rate(row.get(CRASH_FREE_RATE)),
            "healthyUserRate": _rate(row.get(HEALTHY_USER_RATE)),
            "crashFreeUserRate": _rate(row.get(CRASH_FREE_USER_RATE)),
            "markers": marker_rates,
            "classifiers": classifier_rates,
        }

    out: list[ReleaseHealthRow] = []
    for key in current:
        own = numbers_for(key)
        assert own is not None
        previous_release = previous.get(key)
        out.append(
            {
                **own,
                "previous": (
                    numbers_for((key[0], previous_release))
                    if previous_release is not None
                    else None
                ),
            }
        )
    return out


def fetch_release_adoption(
    params: SnubaParams, release: str, granularity: int
) -> list[AdoptionPoint]:
    """The release's sessions and users per bucket, and its share of all the selected projects'
    sessions in the bucket. A session active in several buckets counts in each."""
    series_params = params.copy()
    series_params.granularity_secs = granularity
    release_series = Sessions.run_timeseries_query(
        params=series_params,
        query_string=build_escaped_term_filter("release", [release]),
        y_axes=[SESSIONS, USERS],
        referrer=Referrer.API_SESSIONS_V2_RELEASE_ADOPTION.value,
        config=_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    all_series = Sessions.run_timeseries_query(
        params=series_params,
        query_string="",
        y_axes=[SESSIONS],
        referrer=Referrer.API_SESSIONS_V2_RELEASE_ADOPTION.value,
        config=_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    totals = {
        int(point["time"]): _int(point.get(SESSIONS)) for point in all_series.data.get("data", [])
    }
    points: list[AdoptionPoint] = []
    for point in release_series.data.get("data", []):
        timestamp = int(point["time"])
        sessions = _int(point.get(SESSIONS))
        project_sessions = totals.get(timestamp, 0)
        points.append(
            {
                "timestamp": timestamp,
                "sessions": sessions,
                "users": _int(point.get(USERS)),
                "projectSessions": project_sessions,
                "adoption": _share(sessions, project_sessions),
            }
        )
    return points
