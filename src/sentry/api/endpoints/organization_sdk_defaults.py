from typing import Annotated, TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import quotas
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.apidocs.constants import (
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.organization_examples import OrganizationExamples
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization


class SdkDefaultsResponse(TypedDict):
    replaysSessionSampleRate: Annotated[
        float,
        ApiDescription("Session Replay sample rate for all sessions, from 0 to 1"),
    ]
    replaysOnErrorSampleRate: Annotated[
        float,
        ApiDescription("Session Replay sample rate for sessions with an error, from 0 to 1"),
    ]


@extend_schema(tags=["Organizations"])
@cell_silo_endpoint
class OrganizationSdkDefaultsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.VALUE_DISCOVERY
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    @extend_schema(
        operation_id="retrieveOrganizationSdkDefaults",
        summary="Retrieve an Organization's SDK Setup Defaults",
        parameters=[GlobalParams.ORG_ID_OR_SLUG],
        responses={
            200: inline_sentry_response_serializer("SdkDefaultsResponse", SdkDefaultsResponse),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=OrganizationExamples.RETRIEVE_SDK_DEFAULTS,
    )
    def get(self, request: Request, organization: Organization) -> Response[SdkDefaultsResponse]:
        """
        Return the options that a new SDK setup for this organization should start with.
        Sentry's onboarding, the Sentry CLI, and the docs write them into the code they
        generate.

        The Session Replay sample rates follow the organization's plan. A plan with only
        its included replays and no pay-as-you-go budget for replays gets a session rate
        of 0, so every replay is recorded for a session with an error.
        """
        session_sample_rate, on_error_sample_rate = quotas.backend.get_replay_sample_rate_defaults(
            organization.id
        )
        return Response(
            SdkDefaultsResponse(
                replaysSessionSampleRate=session_sample_rate,
                replaysOnErrorSampleRate=on_error_sample_rate,
            )
        )
