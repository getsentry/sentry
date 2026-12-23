"""Changes near the start of the incident, as seen by the investigation's service account."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from sentry.seer.anomaly_context.reader import SentryReader, read_error
from sentry.seer.anomaly_context.types import (
    FailedLookup,
    FlagChange,
    Lookup,
    LookupName,
    LookupResult,
    NearbyDeploy,
    NearbyRelease,
    NearbyReleases,
    NewIssue,
)
from sentry.seer.anomaly_context.windows import iso

if TYPE_CHECKING:
    from sentry.api.serializers.types import ReleaseSerializerResponse

_PAGE = 100
_DEPLOYS_SHOWN = 10
_OTHER_ENVIRONMENTS_SHOWN = 5
_RELEASES_SHOWN = 10
_FLAG_CHANGES_SHOWN = 20
_NEW_ISSUES = 10
_NAMED_IN_SUMMARY = 3


@dataclass(frozen=True)
class NearbyChanges:
    reader: SentryReader

    def lookups(self) -> list[Lookup | FailedLookup]:
        return [
            self._lookup("deploys", self.deploys),
            self._lookup("releases", self.releases),
            self._lookup("feature_flags", self.feature_flags),
            self._lookup("new_issues", self.new_issues),
        ]

    def _lookup(
        self, name: LookupName, read: Callable[[], tuple[str, LookupResult]]
    ) -> Lookup | FailedLookup:
        try:
            summary, result = read()
            return Lookup(name=name, ok=True, summary=summary, error=None, result=result)
        except Exception as error:
            return FailedLookup(name=name, ok=False, error=read_error(name, error))

    def deploys(self) -> tuple[str, list[NearbyDeploy]]:
        deploys = sorted(
            self.reader.deploys(_PAGE),
            key=lambda deploy: self._nearest_first(deploy["dateFinished"]),
        )
        environment = self.reader.environment
        here = []
        elsewhere: dict[str | None, NearbyDeploy] = {}
        for deploy in deploys:
            nearby = NearbyDeploy(
                release=deploy["release"],
                environment=deploy["environment"],
                at=iso(deploy["dateFinished"]),
                minutesBeforeStart=self._minutes_before(deploy["dateFinished"]),
                projects=[project["slug"] for project in deploy["projects"]],
            )
            if not environment or deploy["environment"] == environment:
                here.append(nearby)
            else:
                elsewhere.setdefault(deploy["environment"], nearby)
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
        return _page_summary(summary, len(deploys)), [*here[:_DEPLOYS_SHOWN], *others]

    def releases(self) -> tuple[str, NearbyReleases]:
        releases = self.reader.releases(_PAGE)
        shipped = [
            (when, release)
            for release in releases
            if (when := self._shipped_at(release)) is not None
            and when in self.reader.windows.changes
        ]
        shipped.sort(key=lambda timed: self._nearest_first(timed[0]))
        near = [
            NearbyRelease(
                version=release["version"],
                at=iso(when),
                deploys=release["deployCount"],
                minutesBeforeStart=self._minutes_before(when),
            )
            for when, release in shipped
        ]
        latest = releases[0]["version"] if releases else None
        summary = (
            _listed(
                [f"{r['version']} at {r['at']} ({_when(r['minutesBeforeStart'])})" for r in near]
            )
            or f"No release from 3h before the start (latest: {latest})"
        )
        return _page_summary(summary, len(releases)), NearbyReleases(
            near=near[:_RELEASES_SHOWN], latest=latest
        )

    def _shipped_at(self, release: ReleaseSerializerResponse) -> datetime | None:
        deploy = release.get("lastDeploy")
        if deploy and deploy["environment"] == self.reader.environment:
            return deploy["dateFinished"]
        return release.get("dateReleased") or release.get("dateCreated")

    def feature_flags(self) -> tuple[str, list[FlagChange]]:
        # The audit log is organization-wide. Rank matching changes by errors in this project.
        logs = self.reader.flag_changes(_PAGE)
        matching = [log for log in logs if self._applies_to_environment(log["tags"])]
        counts = self._errors_by_flag() if matching else {}
        changes = [
            FlagChange(
                flag=log["flag"],
                action=log["action"],
                at=iso(datetime.fromisoformat(log["createdAt"])),
                by=log["createdBy"],
                incidentErrorsWithFlag=counts.get(log["flag"]),
            )
            for log in matching
        ]
        changes.sort(key=lambda change: -(change["incidentErrorsWithFlag"] or 0))
        summary = (
            _listed([_describe_flag_change(change) for change in changes])
            or "No matching feature flag changes from 3h before the start"
        )
        return _page_summary(summary, len(logs)), changes[:_FLAG_CHANGES_SHOWN]

    def _applies_to_environment(self, tags: Mapping[str, object]) -> bool:
        if isinstance(tags.get("environment"), str):
            return tags["environment"] == self.reader.environment
        named = tags.get("environments")
        if isinstance(named, str):
            named = [name.strip() for name in named.split(",") if name.strip()]
        return not isinstance(named, list) or not named or self.reader.environment in named

    def _errors_by_flag(self) -> dict[str, int]:
        try:
            return {
                key["key"]: count
                for key in self.reader.flag_counts()
                if (count := key.get("totalValues")) is not None
            }
        except Exception as error:
            # An unavailable count doesn't invalidate the flag changes.
            read_error("errors_by_flag", error)
            return {}

    def new_issues(self) -> tuple[str, list[NewIssue]]:
        issues = [
            NewIssue(
                id=issue["id"],
                shortId=issue["shortId"],
                title=issue["title"],
                culprit=issue["culprit"],
                firstSeen=iso(seen) if (seen := issue["firstSeen"]) is not None else None,
                count=issue["count"],
                userCount=issue["userCount"],
            )
            for issue in self.reader.new_issues(_NEW_ISSUES)
        ]
        summary = _listed(
            [
                f"{issue['shortId']} '{issue['title']}' first seen {issue['firstSeen']} "
                f"({issue['count']} events, {issue['userCount']} users)"
                for issue in issues
            ]
        )
        return summary or "No issues first seen from 30 min before the start", issues

    def _nearest_first(self, at: datetime) -> tuple[bool, float]:
        """Prioritize changes before the start, since those could have caused it."""
        start = self.reader.windows.incident.start
        return at > start, abs((start - at).total_seconds())

    def _minutes_before(self, at: datetime) -> float:
        return round((self.reader.windows.incident.start - at).total_seconds() / 60, 1) + 0.0


def _page_summary(summary: str, read: int) -> str:
    return f"{summary} (only the newest {_PAGE} were read)" if read == _PAGE else summary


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
