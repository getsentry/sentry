from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from django.urls import reverse

from sentry.testutils.cases import APITestCase, BaseSpansTestCase, SpanTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from tests.sentry.ai_monitoring.test_prompt_cache import CLAUDE, CONFIG

FEATURE = "organizations:gen-ai-prompt-cache-insights"


@patch(
    "sentry.ai_monitoring.endpoints.organization_ai_prompt_cache.ai_model_metadata_config",
    return_value=CONFIG,
)
class OrganizationAIPromptCacheEndpointTest(BaseSpansTestCase, SpanTestCase, APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.url = reverse(
            "sentry-api-0-organization-agent-prompt-cache",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def store_call(
        self,
        conversation_id: str,
        start: datetime,
        *,
        read: int = 0,
        write: int = 0,
        agent: str = "support",
        code: dict[str, str] | None = None,
    ) -> dict[str, object]:
        data: dict[str, object] = {
            "gen_ai.conversation.id": conversation_id,
            "gen_ai.operation.type": "ai_client",
            "gen_ai.provider.name": "anthropic",
            "gen_ai.request.model": CLAUDE,
            "gen_ai.agent.name": agent,
            "gen_ai.usage.input_tokens": read + write + 100,
            "gen_ai.usage.cache_read.input_tokens": read,
            "gen_ai.usage.cache_creation.input_tokens": write,
            **(code or {}),
        }
        return self.create_span(
            {
                "description": "chat",
                "sentry_tags": {"status": "ok", "op": "gen_ai.chat"},
                "data": data,
                "ai_conversation_id": conversation_id,
            },
            start_ts=start,
        )

    def test_requires_feature(self, _: object) -> None:
        response = self.client.get(self.url)
        assert response.status_code == 404

    @with_feature(FEATURE)
    def test_ranks_expired_rewrites_with_drill_down(self, _: object) -> None:
        start = before_now(hours=3)
        code = {"code.file.path": "agents/support.py", "code.function.name": "reply"}
        self.store_spans(
            [
                self.store_call("conv-a", start, write=100_000, code=code),
                self.store_call("conv-a", start + timedelta(minutes=10), write=100_000, code=code),
                self.store_call("conv-b", start, write=100_000, agent="titles"),
                self.store_call(
                    "conv-b", start + timedelta(minutes=1), read=100_000, agent="titles"
                ),
            ]
        )

        response = self.client.get(self.url, {"statsPeriod": "1d", "project": self.project.id})

        assert response.status_code == 200, response.data
        assert response.data["meta"]["sampledConversations"] == 2
        assert response.data["meta"]["sampledCalls"] == 4
        [row] = response.data["data"]
        assert row["model"] == CLAUDE
        assert row["agent"] == "support"
        assert row["callSite"] == {"filePath": "agents/support.py", "function": "reply"}
        assert row["ttlSeconds"] == 300
        assert row["expiredRewrites"] == 1
        assert row["wastedUsd"] == pytest.approx(100_000 * (3.75e-6 - 3e-7))
        assert row["warmingSavingsUsd"] == pytest.approx(row["wastedUsd"] - 2 * 100_000 * 3e-7)
        # The resolved range can run a little past one day.
        assert row["monthlyWastedUsd"] == pytest.approx(row["wastedUsd"] * 30, rel=1e-2)
        [conversation] = row["topConversations"]
        assert conversation["conversationId"] == "conv-a"
        assert conversation["projectId"] == str(self.project.id)

    @with_feature(FEATURE)
    def test_call_site_falls_back_to_code_function(self, _: object) -> None:
        start = before_now(hours=3)
        legacy = {"code.file.path": "agents/support.py", "code.function": "reply"}
        current = {"code.file.path": "agents/support.py", "code.function.name": "reply"}
        self.store_spans(
            [
                self.store_call("conv-a", start, write=100_000, code=legacy),
                self.store_call(
                    "conv-a", start + timedelta(minutes=10), write=100_000, code=legacy
                ),
                self.store_call("conv-b", start, write=100_000, code=current),
                self.store_call(
                    "conv-b", start + timedelta(minutes=10), write=100_000, code=current
                ),
            ]
        )

        response = self.client.get(self.url, {"statsPeriod": "1d", "project": self.project.id})

        assert response.status_code == 200, response.data
        [row] = response.data["data"]
        assert row["callSite"] == {"filePath": "agents/support.py", "function": "reply"}
        assert row["expiredRewrites"] == 2

    @with_feature(FEATURE)
    def test_query_filters_calls(self, _: object) -> None:
        start = before_now(hours=3)
        self.store_spans(
            [
                self.store_call("conv-a", start, write=100_000),
                self.store_call("conv-a", start + timedelta(minutes=10), write=100_000),
            ]
        )

        response = self.client.get(
            self.url, {"statsPeriod": "1d", "query": "gen_ai.agent.name:other"}
        )

        assert response.status_code == 200, response.data
        assert response.data["data"] == []
        assert response.data["meta"]["sampledConversations"] == 0
