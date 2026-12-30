"""Find deploys, releases, feature flag changes and new issues near the incident start."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, TypedDict

from django.db.models import Max, Q, prefetch_related_objects

from sentry import search, tagstore
from sentry.api.bases.organization import (
    OrganizationEventPermission,
    OrganizationPermission,
    OrganizationReleasePermission,
)
from sentry.api.event_search import SearchFilter, SearchKey, SearchValue
from sentry.api.serializers import serialize
from sentry.api.serializers.models.group_stream import StreamGroupSerializerSnuba
from sentry.apidocs.descriptions import ApiDescription
from sentry.flags.models import ActionEnum, FlagAuditLogModel
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.release import Release, ReleaseStatus
from sentry.models.releases.release_project import ReleaseProject
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope, ReadFailure
from sentry.snuba.dataset import Dataset
from sentry.snuba.referrer import Referrer

_PAGE = 100
_DEPLOYS_SHOWN = 10
_OTHER_ENVIRONMENTS_SHOWN = 5
_RELEASES_SHOWN = 10
_FLAG_CHANGES_SHOWN = 20
_NEW_ISSUES = 10
_NAMED_IN_SUMMARY = 3


class NearbyDeploy(TypedDict):
    release: str
    environment: Annotated[
        str | None,
        ApiDescription(
            "The environment's name as the deploy recorded it, which can differ from the events'"
        ),
    ]
    at: datetime
    minutes_before_start: Annotated[float, ApiDescription("Negative after the incident started")]
    projects: list[str]


class NearbyRelease(TypedDict):
    version: str
    at: datetime
    deploys: int
    minutes_before_start: Annotated[float, ApiDescription("Negative after the incident started")]


class NearbyReleases(TypedDict):
    near: list[NearbyRelease]
    latest: Annotated[
        str | None, ApiDescription("The newest release in this environment, near the start or not")
    ]


class FlagChange(TypedDict):
    flag: str
    action: str
    at: datetime
    by: str | None
    incident_errors_with_flag: Annotated[
        int | None,
        ApiDescription("Errors during the incident that evaluated the flag. Null when not known"),
    ]


class NewIssue(TypedDict):
    id: str
    short_id: str | None
    title: str
    culprit: str | None
    first_seen: datetime | None
    count: str
    user_count: int


class ChangeGroup(TypedDict):
    ok: Literal[True]
    summary: str
    error: None


class DeployGroup(ChangeGroup):
    kind: Literal["deploys"]
    changes: list[NearbyDeploy]


class ReleaseGroup(ChangeGroup):
    kind: Literal["releases"]
    changes: NearbyReleases


class FeatureFlagGroup(ChangeGroup):
    kind: Literal["feature_flags"]
    changes: list[FlagChange]


class NewIssueGroup(ChangeGroup):
    kind: Literal["new_issues"]
    changes: list[NewIssue]


# The OpenAPI schema can't read type aliases made with a type statement.
NearbyChangeGroup = DeployGroup | ReleaseGroup | FeatureFlagGroup | NewIssueGroup
ChangeKind = Literal["deploys", "releases", "feature_flags", "new_issues"]


class FailedChangeGroup(ReadFailure):
    kind: ChangeKind


@dataclass(frozen=True)
class NearbyChanges:
    scope: InvestigationScope

    def read_all(self) -> list[NearbyChangeGroup | FailedChangeGroup]:
        return [
            self._read("deploys", OrganizationReleasePermission, self.deploys),
            self._read("releases", OrganizationReleasePermission, self.releases),
            self._read("feature_flags", OrganizationPermission, self.feature_flags),
            self._read("new_issues", OrganizationEventPermission, self.new_issues),
        ]

    def _read(
        self,
        kind: ChangeKind,
        permission: type[OrganizationPermission],
        read: Callable[[], NearbyChangeGroup],
    ) -> NearbyChangeGroup | FailedChangeGroup:
        try:
            self.scope.require(permission)
            return read()
        except Exception as error:
            return FailedChangeGroup(
                kind=kind, ok=False, error=self.scope.report_failure(kind, error)
            )

    def deploys(self) -> DeployGroup:
        # Deploy tools may use a different environment name from events.
        period = self.scope.windows.deploys
        project = self.scope.project
        deploys = list(
            Deploy.objects.filter(
                organization_id=self.scope.organization.id,
                release_id__in=ReleaseProject.objects.filter(project=project).values("release_id"),
                date_finished__gte=period.start,
                date_finished__lt=period.end,
            )
            .values_list("release__version", "environment_id", "date_finished")
            .order_by("-date_finished", "-id")[:_PAGE]
        )
        environments = dict(
            Environment.objects.filter(
                organization_id=self.scope.organization.id,
                id__in={env_id for _, env_id, _ in deploys},
            ).values_list("id", "name")
        )
        environment = self.scope.environment
        here = []
        elsewhere: dict[str | None, NearbyDeploy] = {}
        for version, env_id, finished in sorted(
            deploys, key=lambda row: self._nearest_first(row[2])
        ):
            name = environments.get(env_id)
            nearby = NearbyDeploy(
                release=version,
                environment=name,
                at=finished,
                minutes_before_start=self._minutes_before(finished),
                projects=[project.slug],
            )
            if name == environment:
                here.append(nearby)
            else:
                elsewhere.setdefault(name, nearby)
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
        return DeployGroup(
            kind="deploys",
            ok=True,
            summary=_page_summary(summary, len(deploys)),
            error=None,
            changes=[*here[:_DEPLOYS_SHOWN], *others],
        )

    def releases(self) -> ReleaseGroup:
        # A release can be created days before it ships to this environment.
        environment_id = self.scope.environment_object.id
        releases = list(
            Release.objects.filter(
                Q(status=ReleaseStatus.OPEN) | Q(status=None),
                organization_id=self.scope.organization.id,
                releaseprojectenvironment__project_id=self.scope.project.id,
                releaseprojectenvironment__environment_id=environment_id,
            )
            .values_list(
                "id", "version", "date_released", "date_added", "total_deploys", named=True
            )
            .order_by("-date_added", "-id")[:_PAGE]
        )
        deployed = dict(
            Deploy.objects.filter(
                organization_id=self.scope.organization.id,
                release_id__in=[release.id for release in releases],
                environment_id=environment_id,
                date_finished__lt=self.scope.windows.changes.end,
            )
            .values("release_id")
            .annotate(latest=Max("date_finished"))
            .values_list("release_id", "latest")
        )
        shipped = []
        for release in releases:
            when = deployed.get(release.id) or release.date_released or release.date_added
            if when in self.scope.windows.changes:
                shipped.append((when, release))
        shipped.sort(key=lambda timed: self._nearest_first(timed[0]))
        near = [
            NearbyRelease(
                version=release.version,
                at=when,
                deploys=release.total_deploys or 0,
                minutes_before_start=self._minutes_before(when),
            )
            for when, release in shipped
        ]
        latest = releases[0].version if releases else None
        summary = (
            _listed(
                [f"{r['version']} at {r['at']} ({_when(r['minutes_before_start'])})" for r in near]
            )
            or f"No release from 3h before the start (latest: {latest})"
        )
        return ReleaseGroup(
            kind="releases",
            ok=True,
            summary=_page_summary(summary, len(releases)),
            error=None,
            changes=NearbyReleases(near=near[:_RELEASES_SHOWN], latest=latest),
        )

    def feature_flags(self) -> FeatureFlagGroup:
        # The audit log is organization-wide. Rank matching changes by errors in this project.
        period = self.scope.windows.changes
        logs = list(
            FlagAuditLogModel.objects.filter(
                organization_id=self.scope.organization.id,
                created_at__gte=period.start,
                created_at__lt=period.end,
            ).order_by("-created_at", "-id")[:_PAGE]
        )
        matching = [log for log in logs if self._applies_to_environment(log.tags)]
        counts = self._errors_by_flag() if matching else {}
        changes = [
            FlagChange(
                flag=log.flag,
                action=ActionEnum.to_string(log.action),
                at=log.created_at,
                by=log.created_by,
                incident_errors_with_flag=counts.get(log.flag),
            )
            for log in matching
        ]
        changes.sort(key=lambda change: -(change["incident_errors_with_flag"] or 0))
        summary = (
            _listed([_describe_flag_change(change) for change in changes])
            or "No matching feature flag changes from 3h before the start"
        )
        return FeatureFlagGroup(
            kind="feature_flags",
            ok=True,
            summary=_page_summary(summary, len(logs)),
            error=None,
            changes=changes[:_FLAG_CHANGES_SHOWN],
        )

    def _applies_to_environment(self, tags: Mapping[str, object]) -> bool:
        if isinstance(tags.get("environment"), str):
            return tags["environment"] == self.scope.environment
        named = tags.get("environments")
        if isinstance(named, str):
            named = [name.strip() for name in named.split(",") if name.strip()]
        return not isinstance(named, list) or not named or self.scope.environment in named

    def _errors_by_flag(self) -> dict[str, int]:
        try:
            period = self.scope.windows.incident
            flags = tagstore.flag_backend.get_tag_keys_for_projects(
                [self.scope.project.id],
                [self.scope.environment_object.id],
                period.start,
                period.end,
                use_cache=False,
                dataset=Dataset.Events,
                tenant_ids={"organization_id": self.scope.organization.id},
            )
            return {flag.key: flag.count for flag in flags if flag.count is not None}
        except Exception as error:
            # An unavailable count doesn't invalidate the flag changes.
            self.scope.report_failure("errors_by_flag", error)
            return {}

    def new_issues(self) -> NewIssueGroup:
        period = self.scope.windows.new_issues
        project = self.scope.project
        environment = self.scope.environment_object
        groups = list(
            search.backend.query(
                projects=[project],
                environments=[environment],
                search_filters=[
                    SearchFilter(SearchKey("first_seen"), ">=", SearchValue(period.start))
                ],
                date_from=period.start,
                date_to=period.end,
                limit=_NEW_ISSUES,
                referrer=Referrer.ANOMALY_DETECTION_ENRICH.value,
            )
        )
        prefetch_related_objects(groups, "project")
        stats = StreamGroupSerializerSnuba(
            environment_ids=[environment.id],
            organization_id=self.scope.organization.id,
            project_ids=[project.id],
            start=period.start,
            end=period.end,
            collapse=["base", "unhandled", "lifetime", "filtered"],
        )
        issues = [
            NewIssue(
                id=issue["id"],
                short_id=group.qualified_short_id,
                title=group.title,
                culprit=group.culprit or None,
                first_seen=issue["firstSeen"],
                count=issue["count"],
                user_count=issue["userCount"],
            )
            for group, issue in zip(
                groups, serialize(groups, user=None, serializer=stats), strict=True
            )
        ]
        summary = _listed(
            [
                f"{issue['short_id']} '{issue['title']}' first seen {issue['first_seen']} "
                f"({issue['count']} events, {issue['user_count']} users)"
                for issue in issues
            ]
        )
        return NewIssueGroup(
            kind="new_issues",
            ok=True,
            summary=summary or "No issues first seen from 30 min before the start",
            error=None,
            changes=issues,
        )

    def _nearest_first(self, at: datetime) -> tuple[bool, float]:
        """Put changes before the start first, since those could have caused it."""
        start = self.scope.windows.incident.start
        return at > start, abs((start - at).total_seconds())

    def _minutes_before(self, at: datetime) -> float:
        return round((self.scope.windows.incident.start - at).total_seconds() / 60, 1) + 0.0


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
        f"({_when(deploy['minutes_before_start'])})"
    )


def _describe_flag_change(change: FlagChange) -> str:
    errors = change["incident_errors_with_flag"]
    where = "not known whether" if errors is None else str(errors)
    return f"{change['flag']} {change['action']} at {change['at']} ({where} incident errors evaluated it)"
