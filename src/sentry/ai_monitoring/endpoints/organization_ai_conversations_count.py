from typing import TypedDict

from rest_framework.request import Request
from rest_framework.response import Response

from sentry.ai_monitoring.conversation_query import CONVERSATION_RESOLVER_CONFIG
from sentry.ai_monitoring.endpoints.base import AIConversationsEndpointBase
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.utils import handle_query_errors
from sentry.models.organization import Organization
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans

MAX_CONVERSATIONS_COUNT = 10_000


class AIConversationsCountResponse(TypedDict):
    count: int
    # `count` stops here, so a count equal to it means "this many or more".
    maxCount: int


@cell_silo_endpoint
class OrganizationAIConversationsCountEndpoint(AIConversationsEndpointBase):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.AGENT_TRACING

    def get(
        self, request: Request, organization: Organization
    ) -> Response[AIConversationsCountResponse] | Response[None]:
        """Count the conversations that the list endpoint returns for the same filters."""
        try:
            snuba_params = self.get_conversation_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)

        with handle_query_errors():
            query_string, additional_queries = self.compile_query(
                request, organization, snuba_params, request.GET.get("query", "")
            )
            # Conversation filters apply after grouping by conversation, and EAP can't
            # aggregate over groups. So fetch the matching groups and count them here.
            results = Spans.run_table_query(
                params=snuba_params,
                query_string=query_string,
                # EAP drops groups that have none of the selected aggregates. Every span
                # has a timestamp, so selecting it keeps them all.
                selected_columns=["gen_ai.conversation.id", "max(timestamp)"],
                orderby=None,
                offset=0,
                limit=MAX_CONVERSATIONS_COUNT,
                referrer=Referrer.API_AI_CONVERSATIONS_COUNT.value,
                config=CONVERSATION_RESOLVER_CONFIG,
                sampling_mode="HIGHEST_ACCURACY",
                additional_queries=additional_queries,
            )

        return Response({"count": len(results["data"]), "maxCount": MAX_CONVERSATIONS_COUNT})
