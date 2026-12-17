from typing import TypedDict

from rest_framework.request import Request
from rest_framework.response import Response

from sentry import quotas
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization


class SdkDefaultsResponse(TypedDict):
    replaysSessionSampleRate: float
    replaysOnErrorSampleRate: float


@cell_silo_endpoint
class OrganizationSdkDefaultsEndpoint(OrganizationEndpoint):
    """
    Options that new SDK setups of the organization should start with. Onboarding, the
    Sentry CLI and the docs write them into the code they generate, so the defaults can
    follow the organization's plan.
    """

    owner = ApiOwner.VALUE_DISCOVERY
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    def get(self, request: Request, organization: Organization) -> Response:
        session_sample_rate, on_error_sample_rate = quotas.backend.get_replay_sample_rate_defaults(
            organization.id
        )
        return Response(
            SdkDefaultsResponse(
                replaysSessionSampleRate=session_sample_rate,
                replaysOnErrorSampleRate=on_error_sample_rate,
            )
        )
