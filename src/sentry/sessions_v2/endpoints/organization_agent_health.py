from __future__ import annotations

from typing import Any

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.auth.principal import acting_user_id
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.sessions_v2.agent_pack import (
    DASHBOARD_WIDGETS,
    PRESET_CLASSIFIERS,
    PRESET_MARKERS,
    disable_pack,
    enable_pack,
    pack_state,
)
from sentry.sessions_v2.endpoints.organization_sessions import has_sessions_v2
from sentry.telemetry_classifiers.prebuilt import PREBUILT_CLASSIFIERS


class AgentHealthPackPermission(OrganizationPermission):
    # Enabling creates monitors and a dashboard for a project: project write access, checked in
    # the handler, like creating a monitor.
    scope_map = {
        "GET": ["org:read", "org:write", "org:admin"],
        "PUT": ["org:read", "org:write", "org:admin"],
    }


class AgentHealthPackSerializer(serializers.Serializer[dict[str, Any]]):
    projectId = serializers.IntegerField()
    enabled = serializers.BooleanField()


def _contents() -> dict[str, Any]:
    return {
        "markers": [{"name": m.name, "query": m.query} for m in PRESET_MARKERS],
        "classifiers": [PREBUILT_CLASSIFIERS[key].name for key in PRESET_CLASSIFIERS],
        "monitors": [
            "Agent not helpful: anomaly",
            "Tool call failures by MCP client",
            "Healthy agent sessions: anomaly",
            "Tool loops",
        ],
        "widgets": [widget[0] for widget in DASHBOARD_WIDGETS],
    }


@cell_silo_endpoint
class OrganizationAgentHealthPackEndpoint(OrganizationEndpoint):
    owner = ApiOwner.TELEMETRY_EXPERIENCE
    publish_status = {"GET": ApiPublishStatus.EXPERIMENTAL, "PUT": ApiPublishStatus.EXPERIMENTAL}
    permission_classes = (AgentHealthPackPermission,)

    def get(self, request: Request, organization: Organization) -> Response:
        """Whether the AI agent health pack is on for each selected project, what it created, and
        what the pack contains."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        projects = self.get_projects(request, organization)
        return Response(
            {
                "contents": _contents(),
                "projects": [
                    {"projectId": project.id, "slug": project.slug, **pack_state(project)}
                    for project in projects
                ],
            }
        )

    def put(self, request: Request, organization: Organization) -> Response:
        """Turn the pack on or off for one project. On creates its markers, classifiers,
        monitors and dashboard; off removes what it created."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = AgentHealthPackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = Project.objects.get_or_none(
            id=serializer.validated_data["projectId"], organization_id=organization.id
        )
        if project is None or not request.access.has_project_scope(project, "project:write"):
            return Response({"detail": "You can't change this project."}, status=403)
        if serializer.validated_data["enabled"]:
            state = enable_pack(project, acting_user_id(request.user))
        else:
            state = disable_pack(project)
        return Response({"projectId": project.id, "slug": project.slug, **state})
