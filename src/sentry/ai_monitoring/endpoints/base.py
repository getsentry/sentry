from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import ParseError
from rest_framework.request import Request

from sentry import features
from sentry.ai_monitoring.conversation_query import (
    CONVERSATION_RESOLVER_CONFIG,
    compile_conversation_query,
    split_classifier_filters,
)
from sentry.ai_monitoring.utils import (
    MAX_RETENTION_DAYS,
    get_time_range_error,
    has_time_range_params,
)
from sentry.api.bases import OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.models.organization import Organization
from sentry.search.eap.types import AdditionalQueries
from sentry.search.events.types import SnubaParams
from sentry.snuba.spans_rpc import Spans


class AIConversationsEndpointBase(OrganizationEventsEndpointBase):
    """Resolves the filters of a conversation search, so its list and its count agree."""

    permission_classes = (OrganizationTelemetryPermission,)

    def get_conversation_snuba_params(
        self, request: Request, organization: Organization
    ) -> SnubaParams:
        snuba_params = self.get_snuba_params(request, organization)
        now = timezone.now()
        if time_range_error := get_time_range_error(request, snuba_params, now):
            raise ParseError(time_range_error)
        # The shared API default is 90 days; keep the list inside what details can load.
        if not has_time_range_params(request) and snuba_params.start:
            snuba_params.start = max(snuba_params.start, now - timedelta(days=MAX_RETENTION_DAYS))
        return snuba_params

    def compile_query(
        self,
        request: Request,
        organization: Organization,
        snuba_params: SnubaParams,
        user_query: str,
    ) -> tuple[str, AdditionalQueries | None]:
        resolver = Spans.get_resolver(snuba_params, CONVERSATION_RESOLVER_CONFIG)
        additional_queries: AdditionalQueries | None = None
        if features.has("organizations:classifiers-ui", organization, actor=request.user):
            user_query, classifier_filters = split_classifier_filters(user_query, resolver)
            additional_queries = AdditionalQueries(enrichment=classifier_filters)
        return compile_conversation_query(user_query, resolver), additional_queries
