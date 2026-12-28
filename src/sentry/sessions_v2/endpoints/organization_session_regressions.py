from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, TypedDict

from django.db.models import Q
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.paginator import ChainPaginator, OffsetPaginator
from sentry.apidocs.response_types import as_validation_errors
from sentry.models.group import Group, GroupStatus
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.organization import Organization
from sentry.sessions_v2.endpoints.organization_sessions import (
    _SessionsEndpointBase,
    has_sessions_v2,
)
from sentry.sessions_v2.grouptype import SessionHealthRegressionGroupType

# The most regressions the Sessions view shows at once.
MAX_REGRESSIONS = 50

_TITLE_PREFIX = "Session health regression: "
# The detector's subtitle (`sentry.sessions_v2.detector.describe`): "<what>[ in <release>]:
# <numbers>[, driven by k=v × k=v]" for a marker or classifier, "Sessions N vs M a day over the
# previous week[ in <release>][, driven by k=v]" for the volume.
_RELEASE = re.compile(r"(?: pts| previous week) in (?P<release>\S+?)(?::|,|$)")
_DRIVEN_BY = ", driven by "


class SplitTerm(TypedDict):
    key: str
    value: str


class OpenPeriod(TypedDict):
    start: str
    end: str | None


class SessionRegression(TypedDict):
    id: str
    shortId: str
    projectId: int
    title: str
    subtitle: str
    status: Literal["ongoing", "resolved"]
    priority: int | None
    firstSeen: str
    lastSeen: str
    release: str | None
    split: list[SplitTerm]
    openPeriods: list[OpenPeriod]


def parse_subtitle(subtitle: str) -> tuple[str | None, list[SplitTerm]]:
    """The release and the cohort a regression names, read back from its subtitle."""
    head, _, driven = subtitle.partition(_DRIVEN_BY)
    match = _RELEASE.search(head)
    split: list[SplitTerm] = []
    for term in driven.split(" × ") if driven else []:
        key, sep, value = term.strip().partition("=")
        if sep and key:
            split.append({"key": key, "value": value})
    return (match.group("release") if match else None), split


class RegressionListSerializer(serializers.Serializer[dict[str, str]]):
    status = serializers.ChoiceField(choices=["open", "all"], required=False, default="open")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


@cell_silo_endpoint
class OrganizationSessionRegressionsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """The session regression detector's issues in the selected projects that were open at
        some point in the date range, newest first: each with its release and the cohort that
        drives it, and its open periods, to place it on the Sessions chart.

        `status=open` (the default) keeps the unresolved ones; `status=all` adds those resolved
        since. Read from Postgres: the issues are the detector's, by issue type.
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = RegressionListSerializer(data={"status": request.GET.get("status", "open")})
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return self.paginate(request=request, paginator=ChainPaginator([]))
        start, end = snuba_params.start, snuba_params.end
        assert start is not None and end is not None

        periods = GroupOpenPeriod.objects.filter(
            Q(date_ended__isnull=True) | Q(date_ended__gte=start),
            date_started__lte=end,
            project_id__in=snuba_params.project_ids,
            group__type=SessionHealthRegressionGroupType.type_id,
        )
        queryset = Group.objects.filter(
            id__in=periods.values("group_id"),
            status__in=(
                [GroupStatus.UNRESOLVED]
                if serializer.validated_data["status"] == "open"
                else [GroupStatus.UNRESOLVED, GroupStatus.RESOLVED]
            ),
        ).select_related("project")

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=("-last_seen", "-id"),
            paginator_cls=OffsetPaginator,
            on_results=serialize_regressions,
            default_per_page=MAX_REGRESSIONS,
            max_per_page=MAX_REGRESSIONS,
        )


def serialize_regressions(groups: list[Group]) -> list[SessionRegression]:
    periods_by_group: dict[int, list[OpenPeriod]] = {}
    for period in GroupOpenPeriod.objects.filter(group__in=groups).order_by("date_started"):
        periods_by_group.setdefault(period.group_id, []).append(
            {"start": period.date_started.isoformat(), "end": _iso(period.date_ended)}
        )

    out: list[SessionRegression] = []
    for group in groups:
        metadata = group.data.get("metadata") or {}
        subtitle = str(metadata.get("value") or "")
        release, split = parse_subtitle(subtitle)
        out.append(
            {
                "id": str(group.id),
                "shortId": group.qualified_short_id or str(group.id),
                "projectId": group.project_id,
                "title": group.title.removeprefix(_TITLE_PREFIX),
                "subtitle": subtitle,
                "status": "ongoing" if group.status == GroupStatus.UNRESOLVED else "resolved",
                "priority": group.priority,
                "firstSeen": group.first_seen.isoformat(),
                "lastSeen": group.last_seen.isoformat(),
                "release": release,
                "split": split,
                "openPeriods": periods_by_group.get(group.id, []),
            }
        )
    return out
