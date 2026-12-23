"""Deploys, releases, flag changes and new issues around an anomaly's start."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from pydantic import BaseModel

from sentry.seer.anomaly_context.types import (
    FlagChange,
    Lookup,
    LookupName,
    NearbyDeploy,
    NearbyRelease,
    NearbyReleases,
    NewIssue,
)
from sentry.seer.anomaly_context.windows import AnomalyWindows, iso

# How many rows of each list are read.
PAGE = 100
_DEPLOYS_SHOWN = 10
_OTHER_ENVIRONMENTS_SHOWN = 5
_RELEASES_SHOWN = 10
_FLAG_CHANGES_SHOWN = 20
_NAMED_IN_SUMMARY = 3


class DeployProject(BaseModel):
    slug: str


class Deploy(BaseModel):
    release: str
    environment: str | None
    dateFinished: datetime
    projects: list[DeployProject]


class LastDeploy(BaseModel):
    environment: str | None
    dateFinished: datetime | None


class Release(BaseModel):
    version: str
    dateCreated: datetime | None
    dateReleased: datetime | None
    deployCount: int
    lastDeploy: LastDeploy | None = None


class FlagLog(BaseModel):
    flag: str
    action: str
    createdAt: datetime
    createdBy: str | None
    tags: dict[str, object]


class Issue(BaseModel):
    id: str
    shortId: str | None
    title: str
    culprit: str | None
    firstSeen: str | None
    count: str
    userCount: int


def deploys_lookup(deploys: list[Deploy], windows: AnomalyWindows, environment: str) -> Lookup:
    start = windows.incident.start
    nearest = [
        NearbyDeploy(
            release=deploy.release,
            environment=deploy.environment,
            at=iso(deploy.dateFinished),
            minutesBeforeStart=_minutes_before(start, deploy.dateFinished),
            projects=[project.slug for project in deploy.projects],
        )
        for deploy in sorted(deploys, key=lambda d: _nearest_first(start, d.dateFinished))
    ]
    here = []
    elsewhere: dict[str | None, NearbyDeploy] = {}
    for deploy in nearest:
        # Events with no environment could come from a deploy to any.
        if not environment or deploy["environment"] == environment:
            here.append(deploy)
        else:
            elsewhere.setdefault(deploy["environment"], deploy)
    others = list(elsewhere.values())[:_OTHER_ENVIRONMENTS_SHOWN]

    if here:
        summary = _listed([_describe_deploy(deploy) for deploy in here])
    elif environment:
        summary = f"No deploy recorded under the environment name {environment}"
    else:
        summary = "No deploy recorded"
    if others:
        summary += (
            f". Nearest to other environments: {_listed([_describe_deploy(d) for d in others])}"
        )
    return _lookup("deploys", summary, [*here[:_DEPLOYS_SHOWN], *others], read=len(deploys))


def releases_lookup(releases: list[Release], windows: AnomalyWindows, environment: str) -> Lookup:
    start = windows.incident.start
    shipped = [
        (when, release)
        for release in releases
        if (when := _shipped_at(release, environment)) is not None and when in windows.changes
    ]
    shipped.sort(key=lambda timed: _nearest_first(start, timed[0]))
    near = [
        NearbyRelease(
            version=release.version,
            at=iso(when),
            deploys=release.deployCount,
            minutesBeforeStart=_minutes_before(start, when),
        )
        for when, release in shipped
    ]
    latest = releases[0].version if releases else None
    summary = (
        _listed([f"{r['version']} at {r['at']} ({_when(r['minutesBeforeStart'])})" for r in near])
        or f"No release from 3h before the start (latest: {latest})"
    )
    return _lookup(
        "releases",
        summary,
        NearbyReleases(near=near[:_RELEASES_SHOWN], latest=latest),
        read=len(releases),
    )


def flags_lookup(
    logs: list[FlagLog], errors_by_flag: Mapping[str, int], environment: str
) -> Lookup:
    """`errors_by_flag` is how many of the incident's errors evaluated each flag, where known."""
    changes = [
        FlagChange(
            flag=log.flag,
            action=log.action,
            at=iso(log.createdAt),
            by=log.createdBy,
            incidentErrorsWithFlag=errors_by_flag.get(log.flag),
        )
        for log in logs
        if _applies_to(log, environment)
    ]
    # Flag changes are organization-wide, so most belong to other projects.
    changes.sort(key=lambda change: -(change["incidentErrorsWithFlag"] or 0))
    summary = (
        _listed([_describe_flag_change(change) for change in changes])
        or "No matching feature flag changes from 3h before the start"
    )
    return _lookup("feature_flags", summary, changes[:_FLAG_CHANGES_SHOWN], read=len(logs))


def new_issues_lookup(issues: list[Issue]) -> Lookup:
    found = [
        NewIssue(
            id=issue.id,
            shortId=issue.shortId,
            title=issue.title,
            culprit=issue.culprit,
            firstSeen=issue.firstSeen,
            count=issue.count,
            userCount=issue.userCount,
        )
        for issue in issues
    ]
    summary = (
        _listed(
            [
                f"{issue['shortId']} '{issue['title']}' first seen {issue['firstSeen']} "
                f"({issue['count']} events, {issue['userCount']} users)"
                for issue in found
            ]
        )
        or "No issues first seen from 30 min before the start"
    )
    return _lookup("new_issues", summary, found, read=len(issues))


def failed_lookup(name: LookupName, error: str) -> Lookup:
    return Lookup(name=name, ok=False, summary="", error=error, result=None)


def _lookup(
    name: LookupName,
    summary: str,
    result: Sequence[NearbyDeploy] | NearbyReleases | Sequence[FlagChange] | Sequence[NewIssue],
    *,
    read: int,
) -> Lookup:
    if read == PAGE:
        summary += f" (only the newest {PAGE} were read)"
    return Lookup(name=name, ok=True, summary=summary, error=None, result=result)


def _shipped_at(release: Release, environment: str) -> datetime | None:
    deploy = release.lastDeploy
    if deploy and deploy.dateFinished and deploy.environment == environment:
        return deploy.dateFinished
    return release.dateReleased or release.dateCreated


def _applies_to(log: FlagLog, environment: str) -> bool:
    """Whether a flag change's tags allow this environment. Most name none."""
    if isinstance(log.tags.get("environment"), str):
        return log.tags["environment"] == environment
    named = log.tags.get("environments")
    if isinstance(named, str):
        named = [name.strip() for name in named.split(",") if name.strip()]
    return not isinstance(named, list) or not named or environment in named


def _nearest_first(start: datetime, at: datetime) -> tuple[bool, float]:
    """Sorts what came before the start first, as only that can have caused it."""
    return at > start, abs((start - at).total_seconds())


def _minutes_before(start: datetime, at: datetime) -> float:
    # Adding 0.0 turns the -0.0 of a moment after the start into 0.0.
    return round((start - at).total_seconds() / 60, 1) + 0.0


def _listed(items: Sequence[str]) -> str:
    more = len(items) - _NAMED_IN_SUMMARY
    return "; ".join([*items[:_NAMED_IN_SUMMARY], *([f"and {more} more"] if more > 0 else [])])


def _when(minutes_before: float) -> str:
    side = "after" if minutes_before < 0 else "before"
    return f"{abs(minutes_before)} min {side} the start"


def _describe_deploy(deploy: NearbyDeploy) -> str:
    return (
        f"{deploy['release']} to {deploy['environment']} at {deploy['at']} "
        f"({_when(deploy['minutesBeforeStart'])})"
    )


def _describe_flag_change(change: FlagChange) -> str:
    errors = change["incidentErrorsWithFlag"]
    where = "not known whether" if errors is None else str(errors)
    return f"{change['flag']} {change['action']} at {change['at']} ({where} incident errors evaluated it)"
