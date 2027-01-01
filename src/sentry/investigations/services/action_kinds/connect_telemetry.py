from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, TypedDict

from django.db import router, transaction
from django.db.models import QuerySet
from rest_framework import serializers

from sentry import features
from sentry.apidocs.descriptions import ApiDescription
from sentry.auth.access import Access
from sentry.auth.principal import RequestPrincipal
from sentry.hybridcloud.rpc.service import RpcException
from sentry.models.organization import Organization
from sentry.notebooks.contracts import ActionPayloadSerializer
from sentry.notebooks.models import Notebook, NotebookActionRequest, NotebookActionRequestState
from sentry.notebooks.services.action_kinds.base import (
    ActionInvalid,
    ActionKind,
    ApplyContext,
    CannotApplyReason,
    FollowUpCommand,
)
from sentry.seer.agent.monitoring_providers import org_monitoring_provider_registry

logger = logging.getLogger(__name__)

CONNECT_TELEMETRY_ACTION = "connect_telemetry"
TelemetryProvider = Literal["datadog", "gcp", "grafana", "custom-mcp"]
TELEMETRY_PROVIDERS: tuple[TelemetryProvider, ...] = ("datadog", "gcp", "grafana", "custom-mcp")

TELEMETRY_FEATURE = "organizations:seer-infra-telemetry"
# The scope the integration pipeline needs to install a provider.
_INSTALL_SCOPE = "org:integrations"


class ConnectTelemetryActionSerializer(ActionPayloadSerializer):
    provider = serializers.ChoiceField(choices=TELEMETRY_PROVIDERS)


class ConnectTelemetryAppliedDetails(TypedDict):
    provider: Annotated[
        TelemetryProvider, ApiDescription("The telemetry provider that was connected")
    ]


def _enabled(organization: Organization, provider: TelemetryProvider) -> bool:
    return features.has(TELEMETRY_FEATURE, organization) and (
        provider != "custom-mcp"
        or features.has("organizations:integrations-custom-mcp", organization)
    )


def telemetry_available(organization: Organization, provider: TelemetryProvider) -> bool:
    """Whether Seer can read this provider for the organization. Only org integrations count."""

    monitoring_provider = org_monitoring_provider_registry.get(provider)()
    return bool(monitoring_provider.build_connection(organization)) and (
        monitoring_provider.is_verified(organization)
    )


class TelemetrySuggestionFilter:
    """Check the org connection once per provider for this notebook read or write."""

    def __init__(self) -> None:
        self._needed: dict[tuple[int, TelemetryProvider], bool] = {}

    def should_show(self, organization_id: int, action: Mapping[str, object] | None) -> bool:
        if not action or action.get("kind") != CONNECT_TELEMETRY_ACTION:
            return True
        provider = action.get("provider")
        if provider not in TELEMETRY_PROVIDERS:
            return False
        key = (organization_id, provider)
        if key not in self._needed:
            organization = Organization.objects.get_from_cache(id=organization_id)
            try:
                self._needed[key] = _enabled(organization, provider) and not telemetry_available(
                    organization, provider
                )
            except RpcException:
                # An unavailable lookup doesn't establish that the integration is missing.
                logger.warning(
                    "investigations.telemetry_suggestion.lookup_failed",
                    extra={"organization_id": organization_id, "provider": provider},
                    exc_info=True,
                )
                self._needed[key] = False
        return self._needed[key]


def _provider(action_request: NotebookActionRequest) -> TelemetryProvider:
    payload = action_request.action_payload
    assert payload is not None
    return payload["provider"]


def telemetry_provider_for_integration(integration_provider: str) -> TelemetryProvider | None:
    if integration_provider in TELEMETRY_PROVIDERS:
        return integration_provider
    return None


def open_connect_requests(
    organization_id: int, provider: TelemetryProvider
) -> QuerySet[NotebookActionRequest]:
    return NotebookActionRequest.objects.filter(
        notebook__organization_id=organization_id,
        action_kind=CONNECT_TELEMETRY_ACTION,
        state=NotebookActionRequestState.SUGGESTED,
        action_payload__provider=provider,
    )


class ConnectTelemetryKind(ActionKind[ConnectTelemetryAppliedDetails]):
    kind = CONNECT_TELEMETRY_ACTION
    payload_serializer = ConnectTelemetryActionSerializer
    applied_details = ConnectTelemetryAppliedDetails

    def cannot_apply_reasons(
        self,
        action_requests: Sequence[NotebookActionRequest],
        *,
        notebooks: dict[int, Notebook],
        access: Access,
        user: RequestPrincipal,
    ) -> dict[int, CannotApplyReason | None]:
        can_install = access.has_scope(_INSTALL_SCOPE)
        reasons: dict[int, CannotApplyReason | None] = {}
        for item in action_requests:
            if not _enabled(notebooks[item.notebook_id].organization, _provider(item)):
                reasons[item.id] = CannotApplyReason.UNSUPPORTED_ACTION
            elif not can_install:
                reasons[item.id] = CannotApplyReason.PERMISSION_DENIED
            else:
                reasons[item.id] = None
        return reasons

    def check_remote(self, investigation: Notebook, action_request: NotebookActionRequest) -> None:
        # The user connects the provider in its integration settings. Applying only records it.
        if not telemetry_available(investigation.organization, _provider(action_request)):
            raise ActionInvalid(["This provider isn't connected yet."])

    def apply(self, context: ApplyContext) -> ConnectTelemetryAppliedDetails:
        return {"provider": _provider(context.action_request)}

    def follow_up_command(self, action_request: NotebookActionRequest) -> FollowUpCommand:
        # Seer starts the re-run, or holds it until the busy run completes.
        return {
            "type": "rerun_after_connection",
            "payload": {"provider": _provider(action_request)},
        }

    def after_upsert(self, action_request: NotebookActionRequest) -> None:
        from sentry.tasks.seer.investigation import mark_investigation_telemetry_connected

        provider = _provider(action_request)
        organization_id = Notebook.objects.values_list("organization_id", flat=True).get(
            id=action_request.notebook_id
        )
        # Catch an install that raced this write. Only an install or verification hook
        # should sweep the organization's other open requests.
        transaction.on_commit(
            lambda: mark_investigation_telemetry_connected.delay(
                organization_id=organization_id,
                provider=provider,
                retry=False,
                action_request_id=action_request.id,
            ),
            using=router.db_for_write(NotebookActionRequest),
        )
