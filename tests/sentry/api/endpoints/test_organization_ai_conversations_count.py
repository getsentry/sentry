from datetime import timedelta
from unittest.mock import patch

from sentry.testutils.cases import EnrichmentAttributesTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time

from .test_organization_ai_conversations_base import BaseAIConversationsTestCase

FROZEN_NOW = before_now(days=1).replace(hour=12, minute=0, second=0, microsecond=0)


@freeze_time(FROZEN_NOW)
class OrganizationAIConversationsCountEndpointTest(
    BaseAIConversationsTestCase, EnrichmentAttributesTestCase
):
    endpoint = "sentry-api-0-organization-agent-conversations-count"

    def setUp(self) -> None:
        super().setUp()
        self.timestamp = FROZEN_NOW - timedelta(hours=1)

    def store_conversations(self) -> None:
        # "a" has two LLM calls and a failed tool call, "b" has one LLM call.
        for conversation_id in ("a", "a", "b"):
            self.store_ai_span(conversation_id, self.timestamp, operation_type="ai_client")
        self.store_ai_span(
            "a",
            self.timestamp,
            operation_type="tool",
            tool_name="search",
            status="internal_error",
        )
        # Not a conversation, because it has no AI operation.
        self.store_ai_span("not-ai", self.timestamp)
        # Outside of the requested time range.
        self.store_ai_span("old", self.timestamp - timedelta(days=2), operation_type="ai_client")

    def test_matches_list(self) -> None:
        self.store_conversations()

        for query, expected in [
            ("", 2),
            ("conversation.messages:>1", 1),
            ("conversation.errors:0", 1),
            ("gen_ai.tool.name:search gen_ai.operation.type:ai_client", 1),
            ("conversation.messages:>1 OR conversation.errors:0", 2),
            ("gen_ai.conversation.id:b", 1),
            ("conversation.messages:>5", 0),
        ]:
            params = {"project": [self.project.id], "statsPeriod": "24h", "query": query}
            count = self.get_success_response(self.organization.slug, qs_params=params)
            assert count.data == {"count": expected, "maxCount": 10_000}, query

            conversations = self.client.get(
                f"/api/0/organizations/{self.organization.slug}/agents/conversations/",
                {**params, "per_page": 100},
                format="json",
            )
            assert len(conversations.data) == expected, query

    def test_stops_at_max_count(self) -> None:
        self.store_conversations()

        with patch(
            "sentry.ai_monitoring.endpoints.organization_ai_conversations_count.MAX_CONVERSATIONS_COUNT",
            1,
        ):
            response = self.get_success_response(
                self.organization.slug,
                qs_params={"project": [self.project.id], "statsPeriod": "24h"},
            )
        assert response.data == {"count": 1, "maxCount": 1}

    def test_classifier_filter(self) -> None:
        self.create_telemetry_classifier(result_attribute="refused")
        for conversation_id, probability in [("yes", 0.9), ("no", 0.1)]:
            span = self.store_ai_span(conversation_id, self.timestamp, operation_type="ai_client")
            result = self.create_enrichment_attributes(
                {"sentry.enrichment.refused": probability},
                timestamp=self.timestamp,
                trace_id=span["trace_id"],
            )
            self.store_eap_items([result])

        with self.feature("organizations:classifiers-ui"):
            response = self.get_success_response(
                self.organization.slug,
                qs_params={
                    "project": [self.project.id],
                    "query": "sentry.enrichment.refused:true",
                },
            )
        assert response.data["count"] == 1

    def test_invalid_query(self) -> None:
        self.get_error_response(
            self.organization.slug,
            qs_params={"project": [self.project.id], "query": "(gen_ai.tool.name:search"},
            status_code=400,
        )

    def test_rejects_time_range_older_than_30_days(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"project": [self.project.id], "statsPeriod": "31d"},
            status_code=400,
        )
        assert response.data == {"detail": "statsPeriod cannot be longer than 30 days"}
