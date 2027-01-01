from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import reduce
from operator import or_
from typing import TypedDict

from django.db.models import Case, IntegerField, Q, QuerySet, Value, When
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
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
from sentry.db.models.fields.bounded import I64_MAX
from sentry.models.dashboard import Dashboard
from sentry.models.group import Group, GroupStatus, parse_short_id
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

PULL_REQUEST_REF_RE = re.compile(r"^(?P<repo>[\w.-]+/[\w.-]+)#(?P<number>[0-9]+)$", re.ASCII)
ID_RE = re.compile(r"^[0-9]+$")

# Matches the labels GroupSerializer returns, which callers already compare against.
ISSUE_STATUS_LABELS = {
    GroupStatus.RESOLVED: "resolved",
    GroupStatus.IGNORED: "ignored",
    GroupStatus.REPROCESSING: "reprocessing",
}
HIDDEN_ISSUE_STATUSES = (
    GroupStatus.PENDING_DELETION,
    GroupStatus.DELETION_IN_PROGRESS,
    GroupStatus.PENDING_MERGE,
)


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


class ResolvedRefs(TypedDict):
    issues: list[ComposerIssue]
    projects: list[ComposerProject]
    dashboards: list[ComposerDashboard]
    monitors: list[ComposerMonitor]


class ComposerReferencesResponse(ResolvedRefs):
    pullRequests: list[ComposerPullRequest]


@dataclass
class ParsedRefs:
    issue_ids: set[int] = field(default_factory=set)
    issue_short_ids: set[str] = field(default_factory=set)
    project_slugs: set[str] = field(default_factory=set)
    dashboard_ids: set[int] = field(default_factory=set)
    monitor_ids: set[int] = field(default_factory=set)
    pull_requests: set[tuple[str, str]] = field(default_factory=set)


def parse_id(value: str) -> int | None:
    if ID_RE.match(value) is None:
        return None
    parsed = int(value)
    return parsed if parsed <= I64_MAX else None


def parse_refs(raw_refs: Sequence[str]) -> ParsedRefs:
    refs = ParsedRefs()
    for raw_ref in raw_refs:
        kind, _, value = raw_ref.partition(":")
        value = value.strip()
        if not value:
            raise serializers.ValidationError(f"Invalid ref: {raw_ref!r}")

        if kind == "issue":
            issue_id = parse_id(value)
            if issue_id is not None:
                refs.issue_ids.add(issue_id)
            elif parse_short_id(value) is not None:
                refs.issue_short_ids.add(value)
            else:
                raise serializers.ValidationError(f"Invalid issue ref: {raw_ref!r}")
        elif kind == "project":
            refs.project_slugs.add(value)
        elif kind in ("dashboard", "monitor"):
            object_id = parse_id(value)
            if object_id is None:
                raise serializers.ValidationError(f"Invalid {kind} ref: {raw_ref!r}")
            ids = refs.dashboard_ids if kind == "dashboard" else refs.monitor_ids
            ids.add(object_id)
        elif kind == "pullRequest":
            match = PULL_REQUEST_REF_RE.match(value)
            if match is None:
                raise serializers.ValidationError(f"Invalid pullRequest ref: {raw_ref!r}")
            refs.pull_requests.add((match["repo"].lower(), match["number"]))
        else:
            raise serializers.ValidationError(f"Unknown ref type: {kind!r}")
    return refs


class ComposerReferencesQuerySerializer(serializers.Serializer[dict[str, object]]):
    query = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=MAX_QUERY_LENGTH,
        help_text="Text to search for. Omit it to only resolve `ref` values.",
    )
    type = serializers.ListField(
        child=serializers.ChoiceField(choices=SEARCH_TYPES),
        required=False,
        help_text="Types to search. Defaults to all of them.",
    )
    ref = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        max_length=MAX_REFS,
        help_text=(
            "References to resolve, such as `issue:PROJ-1A`, `dashboard:12`, or "
            "`pullRequest:owner/repo#123`."
        ),
    )

    contextRef = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        max_length=MAX_REFS,
        help_text=(
            "References from the conversation or page, in the same format as `ref`. "
            "Search results that match them, or that are in their projects, rank first."
        ),
    )
    # Not `project`: OrganizationEndpoint.get_projects reads that as a filter.
    contextProject = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=I64_MAX),
        required=False,
        max_length=MAX_REFS,
        help_text="Project IDs from the page. Search results in these projects rank first.",
    )

    def validate_ref(self, value: list[str]) -> ParsedRefs:
        return parse_refs(value)

    def validate_contextRef(self, value: list[str]) -> ParsedRefs:
        return parse_refs(value)


def first_error(errors: object) -> str:
    while isinstance(errors, (dict, list)):
        errors = next(iter(errors.values() if isinstance(errors, dict) else errors))
    return str(errors)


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
        "status": ISSUE_STATUS_LABELS.get(group.get_status(), "unresolved"),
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


def matches(query: str, *values: str | None) -> bool:
    needle = query.lower()
    return any(needle in value.lower() for value in values if value)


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

    @extend_schema(parameters=[ComposerReferencesQuerySerializer])
    def get(self, request: Request, organization: Organization) -> Response:
        serializer = ComposerReferencesQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            return Response({"detail": first_error(serializer.errors)}, status=400)
        params = serializer.validated_data
        query: str | None = params.get("query")
        types: list[str] = params.get("type") or list(SEARCH_TYPES)
        refs: ParsedRefs = params.get("ref") or ParsedRefs()
        projects = self.get_projects(request, organization, include_all_accessible=True)
        projects_by_id = {project.id: project for project in projects}
        resolved_refs = self.resolve_refs(organization, projects_by_id, refs)
        result: ComposerReferencesResponse = {
            **resolved_refs,
            "pullRequests": self.resolve_pull_requests(organization, refs.pull_requests),
        }

        if query is None:
            return Response(result)

        query = query.strip()
        context = self.resolve_refs(
            organization, projects_by_id, params.get("contextRef") or ParsedRefs()
        )
        context_project_ids = {
            project_id
            for project_id in params.get("contextProject", [])
            if project_id in projects_by_id
        }
        context_project_ids.update(int(project["id"]) for project in context["projects"])
        context_project_ids.update(int(issue["project"]["id"]) for issue in context["issues"])
        context_project_ids.update(
            int(monitor["project"]["id"]) for monitor in context["monitors"] if monitor["project"]
        )

        # Context only reorders matches; it never adds results that don't match the query.
        if "issue" in types:
            issue_matches = merge_unique(
                [i for i in context["issues"] if matches(query, i["title"], i["shortId"])],
                self.search_issues(
                    request, organization, projects_by_id, context_project_ids, query
                ),
                "id",
            )
            result["issues"] = merge_unique(
                result["issues"], issue_matches[:RESULTS_PER_TYPE], "id"
            )
        if "project" in types:
            project_matches = merge_unique(
                [p for p in context["projects"] if matches(query, p["slug"], p["name"])],
                self.search_projects(projects, context_project_ids, query),
                "id",
            )
            result["projects"] = merge_unique(
                result["projects"], project_matches[:RESULTS_PER_TYPE], "id"
            )
        if "dashboard" in types:
            dashboard_matches = merge_unique(
                [d for d in context["dashboards"] if matches(query, d["title"])],
                self.search_dashboards(organization, query),
                "id",
            )
            result["dashboards"] = merge_unique(
                result["dashboards"], dashboard_matches[:RESULTS_PER_TYPE], "id"
            )
        if "monitor" in types:
            monitor_matches = merge_unique(
                [m for m in context["monitors"] if matches(query, m["name"])],
                self.search_monitors(projects_by_id, context_project_ids, query),
                "id",
            )
            result["monitors"] = merge_unique(
                result["monitors"], monitor_matches[:RESULTS_PER_TYPE], "id"
            )

        return Response(result)

    def resolve_refs(
        self, organization: Organization, projects_by_id: dict[int, Project], refs: ParsedRefs
    ) -> ResolvedRefs:
        return {
            "issues": self.resolve_issues(organization, projects_by_id, refs),
            "projects": [
                serialize_project(project)
                for project in projects_by_id.values()
                if project.slug in refs.project_slugs
            ],
            "dashboards": self.resolve_dashboards(organization, refs.dashboard_ids),
            "monitors": self.resolve_monitors(projects_by_id, refs.monitor_ids),
        }

    def resolve_issues(
        self,
        organization: Organization,
        projects_by_id: dict[int, Project],
        refs: ParsedRefs,
    ) -> list[ComposerIssue]:
        groups: list[Group] = []
        if refs.issue_ids:
            groups.extend(
                Group.objects.filter(id__in=refs.issue_ids, project_id__in=projects_by_id)
                .exclude(status__in=HIDDEN_ISSUE_STATUSES)
                .order_by("id")
            )
        # The bulk lookup raises when any short ID is missing, so a stale link
        # would hide the others. There are at most MAX_REFS of these.
        for short_id in sorted(refs.issue_short_ids):
            try:
                groups.append(
                    Group.objects.by_qualified_short_id(
                        organization.id, short_id, project_ids=list(projects_by_id)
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
        context_project_ids: set[int],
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

        boosted: list[ComposerIssue] = []
        context_projects = [
            projects_by_id[project_id] for project_id in sorted(context_project_ids)
        ]
        # Every project in context means the second query would return the same issues.
        if context_projects and len(context_projects) < len(projects):
            boosted = self.query_issues(
                request, organization, projects_by_id, context_projects, query
            )
        found = self.query_issues(request, organization, projects_by_id, projects, query)
        return merge_unique(merge_unique(exact, boosted, "id"), found, "id")[:RESULTS_PER_TYPE]

    def query_issues(
        self,
        request: Request,
        organization: Organization,
        projects_by_id: dict[int, Project],
        projects: list[Project],
        query: str,
    ) -> list[ComposerIssue]:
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
        return [serialize_issue(group, projects_by_id) for group in groups]

    def search_projects(
        self, projects: Sequence[Project], context_project_ids: set[int], query: str
    ) -> list[ComposerProject]:
        needle = query.lower()
        found = [project for project in projects if matches(query, project.slug, project.name)]
        found.sort(
            key=lambda project: (
                project.id not in context_project_ids,
                not project.slug.lower().startswith(needle),
                project.slug,
            )
        )
        return [serialize_project(project) for project in found[:RESULTS_PER_TYPE]]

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
        self, projects_by_id: dict[int, Project], context_project_ids: set[int], query: str
    ) -> list[ComposerMonitor]:
        detectors = self.monitor_queryset(projects_by_id)
        if query:
            detectors = detectors.filter(name__icontains=query)
        if context_project_ids:
            detectors = detectors.annotate(
                outside_context=Case(
                    When(project_id__in=context_project_ids, then=Value(0)),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            ).order_by("outside_context", "-date_updated", "-id")
        else:
            detectors = detectors.order_by("-date_updated", "-id")
        detectors = detectors[:RESULTS_PER_TYPE]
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
