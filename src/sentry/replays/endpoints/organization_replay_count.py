from __future__ import annotations

from django.db.models import F
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.bases.organization_events import (
    LEGACY_DATASETS_BROWNOUT_KEY,
    LEGACY_DATASETS_DEPRECATION_DATE,
    LEGACY_DATASETS_GONE_MESSAGE,
    LEGACY_DATASETS_GONE_RESPONSE,
    OrganizationEventsEndpointBase,
    legacy_datasets_always_gone,
    legacy_replay_data_source_metric_attributes,
    requests_legacy_replay_data_source,
)
from sentry.api.helpers.deprecation import deprecated
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND
from sentry.apidocs.examples.replay_examples import ReplayExamples
from sentry.apidocs.omissions import sentry_schema_serializer
from sentry.apidocs.parameters import (
    GlobalParams,
    OrganizationParams,
)
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.ratelimits.config import RateLimitConfig
from sentry.replays.endpoints.organization_replay_endpoint import OrganizationReplayPermission
from sentry.replays.permissions import has_replay_permission
from sentry.replays.usecases.replay_counts import get_replay_counts
from sentry.search.eap.types import SupportedTraceItemType
from sentry.snuba.dataset import Dataset
from sentry.types.ratelimit import RateLimit, RateLimitCategory


@sentry_schema_serializer(
    omit_from_public_schema={
        "data_source.discover": "Deprecated 2026-07; use errors. Send data_source explicitly.",
        "data_source.events": "Deprecated 2026-09; use errors instead.",
        "data_source.transactions": "Deprecated 2026-07; use spans. Still accepted until blocked.",
    }
)
class ReplayCountQueryParamsValidator(serializers.Serializer):
    query = serializers.CharField(
        required=True,
        help_text="""Filters results by using [query syntax](/product/sentry-basics/search/).

Example: `query=(transaction:foo AND release:abc) OR (transaction:[bar,baz] AND release:def)`
""",
    )
    data_source = serializers.ChoiceField(
        choices=(
            Dataset.Discover.value,
            "errors",
            Dataset.Events.value,
            Dataset.Transactions.value,
            Dataset.IssuePlatform.value,
            SupportedTraceItemType.SPANS.value,
        ),
        default=Dataset.Discover.value,
        help_text="The data source to query replays from.",
    )
    returnIds = serializers.BooleanField(
        default=False, help_text="If true, return issue IDs rather than counts."
    )


@cell_silo_endpoint
@extend_schema(tags=["Replays"])
class OrganizationReplayCountEndpoint(OrganizationEventsEndpointBase):
    """
    Get all the replay ids associated with a set of issues/transactions in discover,
    then verify that they exist in the replays dataset, and return the count.
    """

    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (OrganizationReplayPermission,)

    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=20, window=1),
                RateLimitCategory.USER: RateLimit(limit=20, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=20, window=1),
            }
        }
    )

    @extend_schema(
        examples=ReplayExamples.GET_REPLAY_COUNTS,
        operation_id="getOrganizationReplayCount",
        summary="Retrieve a Count of Replays for a Given Issue or Transaction",
        parameters=[
            GlobalParams.ENVIRONMENT,
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.START,
            GlobalParams.END,
            GlobalParams.STATS_PERIOD,
            OrganizationParams.PROJECT,
            OrganizationParams.PROJECT_ID_OR_SLUG,
            ReplayCountQueryParamsValidator,
        ],
        responses={
            200: inline_sentry_response_serializer("ReplayCounts", dict[int, int]),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            410: LEGACY_DATASETS_GONE_RESPONSE,
        },
    )
    @deprecated(
        LEGACY_DATASETS_DEPRECATION_DATE,
        key=LEGACY_DATASETS_BROWNOUT_KEY,
        applies_to=requests_legacy_replay_data_source,
        gone_message=LEGACY_DATASETS_GONE_MESSAGE,
        always_gone=legacy_datasets_always_gone,
        metric_attributes=legacy_replay_data_source_metric_attributes,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[dict[int, int]] | Response[DetailResponse]:
        """Return a count of replays for a list of issue or transaction IDs.

        The `query` parameter is required. It is a search query that includes exactly one of `issue.id`, `transaction`, or `replay_id` (string or list of strings).
        """
        if not features.has("organizations:session-replay", organization, actor=request.user):
            return Response(status=404)
        if not has_replay_permission(request, organization):
            return Response(status=403)

        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response({})

        if not project_in_org_has_sent_replay(organization):
            return Response({})

        validator = ReplayCountQueryParamsValidator(data=request.GET)
        if not validator.is_valid():
            raise ParseError(validator.errors)
        query_params = validator.validated_data
        data_source = (
            Dataset.Events
            if query_params["data_source"] == "errors"
            else query_params["data_source"]
        )

        with handle_query_errors():
            replay_counts = get_replay_counts(
                snuba_params,
                query_params["query"],
                data_source,
                return_ids=query_params["returnIds"],
            )

        return self.respond(replay_counts)


def project_in_org_has_sent_replay(organization: Organization) -> bool:
    return (
        Project.objects.filter(organization=organization)
        .filter(flags=F("flags").bitor(Project.flags.has_replays))
        .exists()
    )
