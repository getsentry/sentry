from __future__ import annotations

from typing import Any, TypedDict

from django.db import router, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationDetectorPermission, OrganizationEndpoint
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.apidocs.response_types import as_validation_errors
from sentry.constants import ObjectStatus
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.sessions_v2.endpoints.organization_sessions import has_sessions_v2
from sentry.sessions_v2.flag_guardrail import (
    ROLLBACK_PROVIDERS,
    ComparisonResponse,
    GuardrailConfigError,
    call_rollback,
    compare_now,
    guardrail_config,
)
from sentry.sessions_v2.models import FlagGuardrailRollback
from sentry.workflow_engine.endpoints.serializers.detector_serializer import DetectorSerializer
from sentry.workflow_engine.models import Detector
from sentry.workflow_engine.types import DetectorType

# The guardrails a page shows at most.
MAX_GUARDRAILS = 20


class RollbackResponse(TypedDict):
    provider: str
    automatic: bool
    hasToken: bool
    lastCalledAt: str | None
    lastStatus: int | None
    lastError: str | None


class GuardrailResponse(TypedDict):
    monitor: Any
    flag: str
    rateName: str
    comparisons: list[ComparisonResponse]
    rollback: RollbackResponse | None
    error: str | None


def serialize_rollback(rollback: FlagGuardrailRollback | None) -> RollbackResponse | None:
    """What the page may know of a rollback target: never its URL or token, only whether a
    token is set."""
    if rollback is None:
        return None
    return {
        "provider": rollback.provider,
        "automatic": rollback.automatic,
        "hasToken": bool(rollback.token),
        "lastCalledAt": rollback.last_called_at.isoformat() if rollback.last_called_at else None,
        "lastStatus": rollback.last_status,
        "lastError": rollback.last_error,
    }


def _guardrails(organization: Organization, request: Request, flag: str | None) -> Any:
    queryset = Detector.objects.filter(
        project__organization_id=organization.id,
        project__status=ObjectStatus.ACTIVE,
        type=DetectorType.FLAG_ROLLOUT_GUARDRAIL,
        status=ObjectStatus.ACTIVE,
    ).select_related("project__organization")
    if flag:
        queryset = queryset.filter(config__flag=flag)
    return queryset


@cell_silo_endpoint
class OrganizationFlagGuardrailsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.TELEMETRY_EXPERIENCE
    publish_status = {"GET": ApiPublishStatus.EXPERIMENTAL}
    permission_classes = (OrganizationDetectorPermission,)

    def get(self, request: Request, organization: Organization) -> Response:
        """The flag rollout guardrails of the selected projects, of one `flag` when given: each
        with the flag-on against flag-off comparison of every release and cohort in its window
        now, worst first, and where it rolls back to (never the URL or token).

        A guardrail whose marker is gone, or whose query no longer resolves, is returned with
        its `error` and no comparisons."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        projects = self.get_projects(request, organization)
        flag = request.GET.get("flag") or None
        queryset = _guardrails(organization, request, flag).filter(project__in=projects)
        now = timezone.now()

        def on_results(detectors: list[Detector]) -> list[GuardrailResponse]:
            rollbacks = {
                rollback.detector_id: rollback
                for rollback in FlagGuardrailRollback.objects.filter(detector__in=detectors)
            }
            serialized = serialize(detectors, request.user, serializer=DetectorSerializer())
            out: list[GuardrailResponse] = []
            for detector, monitor in zip(detectors, serialized):
                assert detector.project is not None
                config = guardrail_config(detector)
                error = None
                name = ""
                comparisons: list[ComparisonResponse] = []
                try:
                    name, comparisons = compare_now(detector.project, config, now)
                except (GuardrailConfigError, InvalidSearchQuery) as exc:
                    error = str(exc)
                out.append(
                    {
                        "monitor": monitor,
                        "flag": config["flag"],
                        "rateName": name,
                        "comparisons": comparisons,
                        "rollback": serialize_rollback(rollbacks.get(detector.id)),
                        "error": error,
                    }
                )
            return out

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=("name", "id"),
            paginator_cls=OffsetPaginator,
            on_results=on_results,
            default_per_page=MAX_GUARDRAILS,
            max_per_page=MAX_GUARDRAILS,
        )


class RollbackTargetSerializer(serializers.Serializer[dict[str, Any]]):
    provider = serializers.ChoiceField(choices=list(ROLLBACK_PROVIDERS))
    # Both are credentials and never returned: left out, the stored one is kept. The URL is
    # required only when the guardrail has no target yet; an empty token removes it.
    url = serializers.URLField(max_length=2048, required=False)
    token = serializers.CharField(max_length=512, required=False, allow_null=True, allow_blank=True)
    automatic = serializers.BooleanField(required=False, default=True)

    def validate_url(self, value: str) -> str:
        if not value.startswith(("https://", "http://")):
            raise serializers.ValidationError("The URL must be http or https.")
        return value


@cell_silo_endpoint
class OrganizationFlagGuardrailRollbackEndpoint(OrganizationEndpoint):
    owner = ApiOwner.TELEMETRY_EXPERIENCE
    publish_status = {
        "PUT": ApiPublishStatus.EXPERIMENTAL,
        "DELETE": ApiPublishStatus.EXPERIMENTAL,
        "POST": ApiPublishStatus.EXPERIMENTAL,
    }
    permission_classes = (OrganizationDetectorPermission,)

    def _detector(self, request: Request, organization: Organization, detector_id: str) -> Any:
        if not detector_id.isdigit():
            return None
        return (
            _guardrails(organization, request, None)
            .filter(id=int(detector_id), project__in=self.get_projects(request, organization))
            .get_or_none()
        )

    def put(self, request: Request, organization: Organization, detector_id: str) -> Response:
        """Set where the guardrail tells the flag provider to turn its flag off: a
        LaunchDarkly trigger URL, an Unleash or Statsig API URL with its token, or a generic
        webhook (signed with the organization's generic flag signing secret).

        The URL and token are never returned, so an update may leave either out to keep the
        stored one."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        detector = self._detector(request, organization, detector_id)
        if detector is None:
            return Response(status=404)
        serializer = RollbackTargetSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        data = serializer.validated_data
        with transaction.atomic(router.db_for_write(FlagGuardrailRollback)):
            existing = (
                FlagGuardrailRollback.objects.select_for_update()
                .filter(detector=detector)
                .get_or_none()
            )
            url = data.get("url") or (existing.url if existing else None)
            if not url:
                return Response({"url": ["A rollback target needs a URL."]}, status=400)
            if "token" in data:
                token = data["token"] or ""
            else:
                token = existing.token if existing else ""
            rollback, _ = FlagGuardrailRollback.objects.update_or_create(
                detector=detector,
                defaults={
                    "organization_id": organization.id,
                    "provider": data["provider"],
                    "url": url,
                    "token": token,
                    "automatic": data["automatic"],
                },
            )
        return Response(serialize_rollback(rollback))

    def delete(self, request: Request, organization: Organization, detector_id: str) -> Response:
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        detector = self._detector(request, organization, detector_id)
        if detector is None:
            return Response(status=404)
        FlagGuardrailRollback.objects.filter(detector=detector).delete()
        return Response(status=204)

    def post(self, request: Request, organization: Organization, detector_id: str) -> Response:
        """Roll back now: call the flag provider with the guardrail's latest comparison."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        detector = self._detector(request, organization, detector_id)
        if detector is None:
            return Response(status=404)
        rollback = FlagGuardrailRollback.objects.filter(detector=detector).get_or_none()
        if rollback is None:
            return Response({"detail": "This guardrail has no rollback target."}, status=400)
        flag = guardrail_config(detector)["flag"]
        payload = {
            "action": "disable",
            "flag": flag,
            "reason": f"Sentry flag rollout guardrail {detector.name}: rolled back by a person",
            "guardrailId": detector.id,
            "projectId": detector.project_id,
        }
        call_rollback(rollback, flag, payload)
        return Response(serialize_rollback(rollback))
