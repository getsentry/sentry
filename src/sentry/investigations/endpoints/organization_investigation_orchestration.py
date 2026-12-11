from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.apidocs import constants
from sentry.apidocs.parameters import GlobalParams, NotebookParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.investigations.endpoints.serializers.responses import (
    InvestigationOrchestrationResponse,
)
from sentry.investigations.services.orchestration import get_orchestration_projection
from sentry.models.organization import Organization
from sentry.notebooks.endpoints.base import OrganizationNotebookEndpoint, service_error
from sentry.notebooks.models import Notebook
from sentry.notebooks.services.notebooks import NotebookServiceError


@extend_schema(tags=["Investigations"])
@cell_silo_endpoint
class OrganizationInvestigationOrchestrationEndpoint(OrganizationNotebookEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    @extend_schema(
        operation_id="Retrieve Investigation Orchestration",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, NotebookParams.NOTEBOOK_ID],
        request=None,
        responses={
            200: inline_sentry_response_serializer(
                "RetrieveInvestigationOrchestrationResponse", InvestigationOrchestrationResponse
            ),
            400: constants.RESPONSE_BAD_REQUEST,
            401: constants.RESPONSE_UNAUTHORIZED,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
    )
    def get(self, request: Request, organization: Organization, notebook: Notebook) -> Response:
        """
        Poll the agent workflow independently of notebook details. The Seer-owned projection
        includes runId (nullable before dispatch), investigationId, workflowVersion, generation,
        phase, status, notebookRevision, broadScan, hypotheses, report, pendingInput, errors,
        heartbeatAt (nullable), updatedAt, and serverTime. Optional timing and scheduling fields
        may arrive as the workflow progresses. Returns 404 for a notebook without orchestration.
        Requires the organizations:investigations feature and open organization membership.
        """
        try:
            projection = get_orchestration_projection(notebook)
        except NotebookServiceError as error:
            response = service_error(error)
            if response is not None:
                return response
            raise
        return Response(projection)
