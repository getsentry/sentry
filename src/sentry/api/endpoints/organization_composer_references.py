from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import reduce
from operator import or_
from typing import TypedDict

from django.db.models import Q, QuerySet
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import search
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.event_search import SearchFilter
from sentry.api.helpers.group_index.index import parse_and_convert_issue_search_query
from sentry.constants import ObjectStatus
from sentry.models.dashboard import Dashboard
from sentry.models.group import QUERY_STATUS_LOOKUP, Group, parse_short_id
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.pullrequest import PullRequest
from sentry.models.repository import Repository
from sentry.snuba.referrer import Referrer
from sentry.types.group import SUBSTATUS_TO_STR
from sentry.workflow_engine.models.detector import Detector
from sentry.workflow_engine.types import DetectorType

SEARCH_TYPES = ("issue", "project", "dashboard", "monitor")
RESULTS_PER_TYPE = 5
MAX_REFS = 25
MAX_QUERY_LENGTH = 200

MONITOR_DETECTOR_TYPES = (
    DetectorType.METRIC_ISSUE,
    DetectorType.MONITOR_CHECK_IN_FAILURE,
    DetectorType.UPTIME_DOMAIN_FAILURE,
)

PULL_REQUEST_REF_RE = re.compile(r"^(?P<repo>[\w.-]+/[\w.-]+)#(?P<number>\d+)$")


class ComposerProject(TypedDict):
    id: str
    slug: str
    name: str
    platform: str | None


class ComposerIssue(TypedDict):
    id: str
    shortId: str | None
    title: str
    culprit: str | None
    status: str | None
    substatus: str | None
    project: ComposerProject


class ComposerDashboard(TypedDict):
    id: str
    title: str


class ComposerMonitor(TypedDict):
    id: str
    name: str
    type: str
    enabled: bool
    project: ComposerProject | None


class ComposerPullRequest(TypedDict):
    repository: str
    number: int
    title: str | None
    state: str | None
    draft: bool | None
    url: str | None


class ComposerReferencesResponse(TypedDict):
    issues: list[ComposerIssue]
    projects: list[ComposerProject]
    dashboards: list[ComposerDashboard]
    monitors: list[ComposerMonitor]
    pullRequests: list[ComposerPullRequest]


@dataclass
class ParsedRefs:
    issue_ids: set[int] = field(default_factory=set)
    issue_short_ids: set[str] = field(default_factory=set)
    project_slugs: set[str] = field(default_factory=set)
    dashboard_ids: set[int] = field(default_factory=set)
    monitor_ids: set[int] = field(default_factory=set)
    pull_requests: set[tuple[str, str]] = field(default_factory=set)


def parse_refs(raw_refs: Sequence[str]) -> ParsedRefs:
    if len(raw_refs) > MAX_REFS:
        raise ParseError(f"At most {MAX_REFS} refs are allowed.")

    refs = ParsedRefs()
    for raw_ref in raw_refs:
        kind, _, value = raw_ref.partition(":")
        value = value.strip()
        if not value:
            raise ParseError(f"Invalid ref: {raw_ref!r}")

        if kind == "issue":
            if value.isdigit():
                refs.issue_ids.add(int(value))
            elif parse_short_id(value) is not None:
                refs.issue_short_ids.add(value)
            else:
                raise ParseError(f"Invalid issue ref: {raw_ref!r}")
        elif kind == "project":
            refs.project_slugs.add(value)
        elif kind in ("dashboard", "monitor"):
            if not value.isdigit():
                raise ParseError(f"Invalid {kind} ref: {raw_ref!r}")
            ids = refs.dashboard_ids if kind == "dashboard" else refs.monitor_ids
            ids.add(int(value))
        elif kind == "pullRequest":
            match = PULL_REQUEST_REF_RE.match(value)
            if match is None:
                raise ParseError(f"Invalid pullRequest ref: {raw_ref!r}")
            refs.pull_requests.add((match["repo"].lower(), match["number"]))
        else:
            raise ParseError(f"Unknown ref type: {kind!r}")
    return refs


def serialize_project(project: Project) -> ComposerProject:
    return {
        "id": str(project.id),
        "slug": project.slug,
        "name": project.name,
        "platform": project.platform,
    }


def serialize_issue(group: Group, projects_by_id: dict[int, Project]) -> ComposerIssue:
    return {
        "id": str(group.id),
        "shortId": group.qualified_short_id,
        "title": group.title,
        "culprit": group.culprit,
        "status": QUERY_STATUS_LOOKUP.get(group.status),
        "substatus": SUBSTATUS_TO_STR.get(group.substatus) if group.substatus else None,
        "project": serialize_project(projects_by_id[group.project_id]),
    }


def serialize_monitor(detector: Detector, projects_by_id: dict[int, Project]) -> ComposerMonitor:
    project = projects_by_id.get(detector.project_id) if detector.project_id else None
    return {
        "id": str(detector.id),
        "name": detector.name,
        "type": detector.type,
        "enabled": detector.enabled,
        "project": serialize_project(project) if project else None,
    }


def merge_unique[T: Mapping[str, object]](first: list[T], second: list[T], key: str) -> list[T]:
    merged: dict[object, T] = {}
    for item in first + second:
        merged.setdefault(item[key], item)
    return list(merged.values())


@cell_silo_endpoint
class OrganizationComposerReferencesEndpoint(OrganizationEndpoint):
    """
    Backs the references a composer can insert or detect: `#` search across
    issues, projects, dashboards, and monitors, plus exact lookups for links
    pasted into the composer. Pull request state comes from rows kept current by
    the GitHub integration's webhooks; PRs in repositories that aren't connected
    are not returned.
    """

    publish_status = {"GET": ApiPublishStatus.PRIVATE}
    owner = ApiOwner.ML_AI

    def get(self, request: Request, organization: Organization) -> Response:
        query = request.GET.get("query")
        if query is not None and len(query) > MAX_QUERY_LENGTH:
            raise ParseError(f"query must be at most {MAX_QUERY_LENGTH} characters.")

        types = request.GET.getlist("type") or list(SEARCH_TYPES)
        unknown_types = set(types) - set(SEARCH_TYPES)
        if unknown_types:
            raise ParseError(f"Unknown type: {sorted(unknown_types)[0]!r}")

        refs = parse_refs(request.GET.getlist("ref"))
        projects = self.get_projects(request, organization, include_all_accessible=True)
        projects_by_id = {project.id: project for project in projects}

        result: ComposerReferencesResponse = {
            "issues": self.resolve_issues(organization, projects_by_id, refs),
            "projects": [
                serialize_project(project)
                for project in projects
                if project.slug in refs.project_slugs
            ],
            "dashboards": self.resolve_dashboards(organization, refs.dashboard_ids),
            "monitors": self.resolve_monitors(projects_by_id, refs.monitor_ids),
            "pullRequests": self.resolve_pull_requests(organization, refs.pull_requests),
        }

        if query is not None:
            query = query.strip()
            if "issue" in types:
                result["issues"] = merge_unique(
                    result["issues"],
                    self.search_issues(request, organization, projects_by_id, query),
                    "id",
                )
            if "project" in types:
                result["projects"] = merge_unique(
                    result["projects"], self.search_projects(projects, query), "id"
                )
            if "dashboard" in types:
                result["dashboards"] = merge_unique(
                    result["dashboards"], self.search_dashboards(organization, query), "id"
                )
            if "monitor" in types:
                result["monitors"] = merge_unique(
                    result["monitors"], self.search_monitors(projects_by_id, query), "id"
                )

        return Response(result)

    def resolve_issues(
        self,
        organization: Organization,
        projects_by_id: dict[int, Project],
        refs: ParsedRefs,
    ) -> list[ComposerIssue]:
        groups: list[Group] = []
        if refs.issue_ids:
            groups.extend(
                Group.objects.filter(id__in=refs.issue_ids, project_id__in=projects_by_id).order_by(
                    "id"
                )
            )
        if refs.issue_short_ids:
            try:
                groups.extend(
                    Group.objects.by_qualified_short_id_bulk(
                        organization.id,
                        sorted(refs.issue_short_ids),
                        project_ids=list(projects_by_id),
                    )
                )
            except Group.DoesNotExist:
                pass
        return merge_unique([], [serialize_issue(group, projects_by_id) for group in groups], "id")

    def search_issues(
        self,
        request: Request,
        organization: Organization,
        projects_by_id: dict[int, Project],
        query: str,
    ) -> list[ComposerIssue]:
        projects = list(projects_by_id.values())
        if not projects:
            return []

        exact: list[ComposerIssue] = []
        if parse_short_id(query) is not None:
            exact = self.resolve_issues(
                organization, projects_by_id, ParsedRefs(issue_short_ids={query})
            )

        search_filters: list[SearchFilter] | None = None
        if query:
            # Quote the text so `#foo:bar` searches for that text rather than a tag.
            escaped = query.replace("\\", "\\\\").replace('"', '\\"')
            search_filters = [
                search_filter
                for search_filter in parse_and_convert_issue_search_query(
                    f'"{escaped}"', organization, projects, None, request.user
                )
                if isinstance(search_filter, SearchFilter)
            ]
        groups = search.backend.query(
            projects=projects,
            search_filters=search_filters,
            sort_by="date",
            limit=RESULTS_PER_TYPE,
            actor=request.user,
            referrer=Referrer.SEARCH_COMPOSER_REFERENCES,
        )
        found = [serialize_issue(group, projects_by_id) for group in groups]
        return merge_unique(exact, found, "id")[:RESULTS_PER_TYPE]

    def search_projects(self, projects: Sequence[Project], query: str) -> list[ComposerProject]:
        needle = query.lower()
        matches = [
            project
            for project in projects
            if needle in project.slug.lower() or needle in project.name.lower()
        ]
        matches.sort(
            key=lambda project: (not project.slug.lower().startswith(needle), project.slug)
        )
        return [serialize_project(project) for project in matches[:RESULTS_PER_TYPE]]

    def resolve_dashboards(
        self, organization: Organization, dashboard_ids: set[int]
    ) -> list[ComposerDashboard]:
        if not dashboard_ids:
            return []
        dashboards = Dashboard.objects.filter(
            organization_id=organization.id, id__in=dashboard_ids
        ).order_by("id")
        return [{"id": str(d.id), "title": d.title} for d in dashboards]

    def search_dashboards(self, organization: Organization, query: str) -> list[ComposerDashboard]:
        dashboards = Dashboard.objects.filter(organization_id=organization.id)
        if query:
            dashboards = dashboards.filter(title__icontains=query)
        dashboards = dashboards.order_by("-last_visited", "-id")[:RESULTS_PER_TYPE]
        return [{"id": str(d.id), "title": d.title} for d in dashboards]

    def monitor_queryset(self, projects_by_id: dict[int, Project]) -> QuerySet[Detector]:
        return Detector.objects.filter(
            project_id__in=projects_by_id,
            type__in=MONITOR_DETECTOR_TYPES,
            status=ObjectStatus.ACTIVE,
        )

    def resolve_monitors(
        self, projects_by_id: dict[int, Project], monitor_ids: set[int]
    ) -> list[ComposerMonitor]:
        if not monitor_ids:
            return []
        detectors = self.monitor_queryset(projects_by_id).filter(id__in=monitor_ids).order_by("id")
        return [serialize_monitor(detector, projects_by_id) for detector in detectors]

    def search_monitors(
        self, projects_by_id: dict[int, Project], query: str
    ) -> list[ComposerMonitor]:
        detectors = self.monitor_queryset(projects_by_id)
        if query:
            detectors = detectors.filter(name__icontains=query)
        detectors = detectors.order_by("-date_updated", "-id")[:RESULTS_PER_TYPE]
        return [serialize_monitor(detector, projects_by_id) for detector in detectors]

    def resolve_pull_requests(
        self, organization: Organization, pull_requests: set[tuple[str, str]]
    ) -> list[ComposerPullRequest]:
        if not pull_requests:
            return []
        repository_q = reduce(or_, (Q(name__iexact=name) for name in {n for n, _ in pull_requests}))
        repositories = {
            repository.name.lower(): repository
            for repository in Repository.objects.filter(
                repository_q,
                organization_id=organization.id,
                provider="integrations:github",
                status=ObjectStatus.ACTIVE,
            )
        }
        pull_request_qs = [
            Q(repository_id=repositories[name].id, key=number)
            for name, number in pull_requests
            if name in repositories
        ]
        if not pull_request_qs:
            return []

        repositories_by_id = {repository.id: repository for repository in repositories.values()}
        rows = PullRequest.objects.filter(
            reduce(or_, pull_request_qs), organization_id=organization.id
        ).order_by("id")

        serialized: list[ComposerPullRequest] = []
        for row in rows:
            repository = repositories_by_id[row.repository_id]
            serialized.append(
                {
                    "repository": repository.name,
                    "number": int(row.key),
                    "title": row.title,
                    "state": row.state,
                    "draft": row.draft,
                    "url": f"{repository.url}/pull/{row.key}" if repository.url else None,
                }
            )
        return serialized
