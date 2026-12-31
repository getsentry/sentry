from __future__ import annotations

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationIntegrationsPermission
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.utils import to_valid_int_id
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, IntegrationParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import ObjectStatus
from sentry.integrations.api.serializers.models.integration_health import (
    IntegrationHealthResponse,
)
from sentry.integrations.models.integration_health import IntegrationHealth
from sentry.integrations.services.integration import integration_service
from sentry.models.organization import Organization


@extend_schema(tags=["Integrations"])
@cell_silo_endpoint
class OrganizationIntegrationHealthEndpoint(OrganizationEndpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }

    project_scope = {"GET": "org-metadata"}
    permission_classes = (OrganizationIntegrationsPermission,)

    @extend_schema(
        operation_id="listOrganizationIntegrationHealth",
        summary="List the Health of an Organization's Integrations",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IntegrationParams.INTEGRATION_ID,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "IntegrationHealthList", list[IntegrationHealthResponse]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[list[IntegrationHealthResponse]]:
        """
        Lists whether the organization's source code integrations work, and if not, why and since
        when.

        Returns one entry per integration and requirement. An integration without entries has no
        result from the last 30 days, is disabled, or isn't a source code integration.
        """
        # Rows stay until they expire after an integration is uninstalled, so list only those the
        # organization still has. Uninstalling in Sentry changes the organization's link to the
        # integration. Uninstalling on the provider's side changes the integration itself.
        integration_ids = {
            integration.id
            for integration in integration_service.get_integrations(
                organization_id=organization.id,
                status=ObjectStatus.ACTIVE,
                org_integration_status=ObjectStatus.ACTIVE,
            )
        }
        integration_id = request.GET.get("integrationId")
        if integration_id is not None:
            integration_ids &= {to_valid_int_id("integrationId", integration_id)}

        queryset = IntegrationHealth.objects.filter(
            organization_id=organization.id,
            integration_id__in=integration_ids,
            # The cleanup job may not have deleted these yet.
            date_expires__gt=timezone.now(),
        )

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by=("integration_id", "requirement"),
            paginator_cls=OffsetPaginator,
            on_results=lambda results: serialize(results, request.user),
        )
