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
from sentry.models.organization import Organization
from sentry.notebooks.agent import IN_FLIGHT_TITLE_STATUSES, synchronize_title
from sentry.notebooks.endpoints.base import OrganizationNotebookEndpoint
from sentry.notebooks.endpoints.serializers.responses import NotebookTitlePreviewResponse
from sentry.notebooks.models import Notebook
from sentry.seer.agent.client import SeerAgentClient


@extend_schema(tags=["Investigations"])
@cell_silo_endpoint
class OrganizationNotebookTitleGenerationEndpoint(OrganizationNotebookEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    @extend_schema(
        operation_id="Retrieve an Investigation Title Preview",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, NotebookParams.NOTEBOOK_ID],
        request=None,
        responses={
            200: inline_sentry_response_serializer(
                "InvestigationTitlePreviewResponse", NotebookTitlePreviewResponse
            ),
            400: constants.RESPONSE_BAD_REQUEST,
            401: constants.RESPONSE_UNAUTHORIZED,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
    )
    def get(
        self,
        request: Request,
        organization: Organization,
        notebook: Notebook,
    ) -> Response:
        """
        Internal UI polling. Sync and return the title status, if any; preview is always null.
        Requires the organizations:investigations feature and open organization membership.
        """
        if (
            notebook.title_generation_status in IN_FLIGHT_TITLE_STATUSES
            and notebook.title_seer_run
            and notebook.title_seer_run.seer_run_state_id
        ):
            state = SeerAgentClient(organization, request.user).get_run(
                notebook.title_seer_run.seer_run_state_id
            )
            synchronize_title(notebook, state)
            notebook.refresh_from_db()
        response_data: NotebookTitlePreviewResponse = {
            "status": notebook.title_generation_status,
            "preview": None,
        }
        return Response(response_data)
