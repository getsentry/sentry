from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import TypedDict

from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry import features
from sentry.ai_monitoring.prompt_cache import (
    Analysis,
    Call,
    GroupKey,
    GroupTotals,
    analyze,
    cache_policy,
)
from sentry.ai_monitoring.utils import (
    MAX_RETENTION_DAYS,
    get_time_range_error,
    has_time_range_params,
    timestamp_to_float,
)
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.utils import handle_query_errors
from sentry.apidocs.response_types import DetailResponse
from sentry.models.organization import Organization
from sentry.relay.config.ai_model_costs import ai_model_metadata_config
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.referrer import Referrer
from sentry.snuba.rpc_dataset_common import LimitBy
from sentry.snuba.spans_rpc import Spans

# ai_client excludes agent spans, which repeat the token totals of their LLM calls.
LLM_CALL_FILTER = (
    "gen_ai.operation.type:ai_client "
    "!gen_ai.operation.name:embeddings "
    "has:gen_ai.usage.input_tokens "
    "has:gen_ai.request.model"
)
CONVERSATION_FILTER = 'has:gen_ai.conversation.id !gen_ai.conversation.id:""'

PROVIDER = "gen_ai.provider.name"
MODEL = "gen_ai.request.model"
AGENT = "gen_ai.agent.name"
CODE_FILE_PATH = "code.file.path"
CODE_FUNCTION = "code.function.name"
# sentry-conventions keeps `code.function` as a live alias of `code.function.name`, and SDKs such
# as sentry-python still send it. It isn't deprecated, so ingestion doesn't backfill the new name.
LEGACY_CODE_FUNCTION = "code.function"
CONVERSATION_ID = "gen_ai.conversation.id"
INPUT_TOKENS = "gen_ai.usage.input_tokens"
CACHE_READ_TOKENS = "gen_ai.usage.cache_read.input_tokens"
CACHE_WRITE_TOKENS = "gen_ai.usage.cache_creation.input_tokens"
SUM_INPUT_TOKENS = f"sum({INPUT_TOKENS})"
GROUP_COLUMNS = [PROVIDER, MODEL, AGENT, CODE_FILE_PATH, CODE_FUNCTION, LEGACY_CODE_FUNCTION]

# Bounds on how much one request reads: the groups that carry the most input tokens, and the
# calls of the conversations that do. Waste found in those conversations is scaled up to each
# group's total input.
MAX_GROUPS = 200
# Together these cap the calls query at 10,000 rows.
MAX_SAMPLED_CONVERSATIONS = 50
MAX_CALLS_PER_CONVERSATION = 200
MAX_ROWS = 50
MAX_TOP_CONVERSATIONS = 3
DAYS_PER_MONTH = 30


class CallSite(TypedDict):
    filePath: str | None
    function: str | None


class TopConversation(TypedDict):
    conversationId: str
    projectId: str | None
    wastedUsd: float


class PromptCacheRow(TypedDict):
    provider: str | None
    model: str
    agent: str | None
    callSite: CallSite | None
    ttlSeconds: int | None
    calls: int
    conversations: int
    expiredRewrites: int
    prefixChanges: int
    wastedUsd: float
    warmingCostUsd: float
    warmingSavingsUsd: float
    extendedTtlSavingsUsd: float
    monthlyWastedUsd: float
    monthlyWarmingSavingsUsd: float
    monthlyExtendedTtlSavingsUsd: float
    topConversations: list[TopConversation]


class PromptCacheMeta(TypedDict):
    sampledConversations: int
    sampledCalls: int
    unpricedCalls: int
    unsupportedCalls: int
    truncated: bool


class PromptCacheResponse(TypedDict):
    data: list[PromptCacheRow]
    meta: PromptCacheMeta


type Row = Mapping[str, object]


def _optional(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _group_key(row: Row) -> GroupKey:
    return GroupKey(
        provider=_optional(row.get(PROVIDER)),
        model=_optional(row.get(MODEL)) or "",
        agent=_optional(row.get(AGENT)),
        code_file_path=_optional(row.get(CODE_FILE_PATH)),
        code_function=_optional(row.get(CODE_FUNCTION)) or _optional(row.get(LEGACY_CODE_FUNCTION)),
    )


def _project_id(row: Row) -> int | None:
    value = row.get("project.id")
    return value if isinstance(value, int) else None


def _tokens(row: Row, column: str) -> float:
    value = row.get(column)
    return float(value) if isinstance(value, (int, float)) else 0.0


@cell_silo_endpoint
class OrganizationAIPromptCacheEndpoint(OrganizationEventsEndpointBase):
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }
    owner = ApiOwner.AGENT_TRACING

    def get(
        self, request: Request, organization: Organization
    ) -> Response[PromptCacheResponse] | Response[DetailResponse] | Response[None]:
        """Rank models, agents, and call sites by what expired or rewritten prompt caches cost.

        Monthly figures scale the waste found in the conversations with the most input
        tokens up to each group's total input over the selected range.
        """
        if not features.has(
            "organizations:gen-ai-prompt-cache-insights", organization, actor=request.user
        ):
            return Response(status=404)

        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)

        now = timezone.now()
        if time_range_error := get_time_range_error(request, snuba_params, now):
            return Response(DetailResponse(detail=time_range_error), status=400)
        if not has_time_range_params(request) and snuba_params.start:
            snuba_params.start = max(snuba_params.start, now - timedelta(days=MAX_RETENTION_DAYS))

        user_query = request.GET.get("query", "").strip()
        base_filter = f"{LLM_CALL_FILTER} ({user_query})" if user_query else LLM_CALL_FILTER

        with handle_query_errors():
            group_inputs = self._fetch_group_inputs(snuba_params, base_filter)
            conversation_ids = self._fetch_conversation_ids(snuba_params, base_filter)
            calls = (
                self._fetch_calls(snuba_params, base_filter, conversation_ids)
                if conversation_ids
                else []
            )

        analysis = analyze(calls, ai_model_metadata_config())
        rows = self._build_rows(snuba_params, analysis, group_inputs)
        return Response(
            PromptCacheResponse(
                data=rows,
                meta={
                    "sampledConversations": len(conversation_ids),
                    "sampledCalls": len(calls),
                    "unpricedCalls": analysis.unpriced_calls,
                    "unsupportedCalls": analysis.unsupported_calls,
                    "truncated": len(group_inputs) >= MAX_GROUPS
                    or any(
                        count >= MAX_CALLS_PER_CONVERSATION
                        for count in Counter(call.conversation_id for call in calls).values()
                    ),
                },
            )
        )

    def _run(
        self,
        snuba_params: SnubaParams,
        query_string: str,
        selected_columns: list[str],
        orderby: list[str],
        limit: int,
        referrer: Referrer,
        limit_by: LimitBy | None = None,
    ) -> Sequence[Row]:
        return Spans.run_table_query(
            params=snuba_params,
            query_string=query_string,
            selected_columns=selected_columns,
            orderby=orderby,
            offset=0,
            limit=limit,
            referrer=referrer.value,
            config=SearchResolverConfig(auto_fields=True),
            sampling_mode="HIGHEST_ACCURACY",
            limit_by=limit_by,
        ).get("data", [])

    @traces.trace
    def _fetch_group_inputs(
        self, snuba_params: SnubaParams, base_filter: str
    ) -> dict[GroupKey, float]:
        """Extrapolated input tokens per group, to scale the sampled conversations up to."""
        rows = self._run(
            snuba_params,
            base_filter,
            [*GROUP_COLUMNS, SUM_INPUT_TOKENS],
            [f"-{SUM_INPUT_TOKENS}"],
            MAX_GROUPS,
            Referrer.API_AI_PROMPT_CACHE_GROUPS,
        )
        inputs: dict[GroupKey, float] = defaultdict(float)
        for row in rows:
            inputs[_group_key(row)] += _tokens(row, SUM_INPUT_TOKENS)
        return dict(inputs)

    @traces.trace
    def _fetch_conversation_ids(self, snuba_params: SnubaParams, base_filter: str) -> list[str]:
        rows = self._run(
            snuba_params,
            f"{base_filter} {CONVERSATION_FILTER}",
            [CONVERSATION_ID, SUM_INPUT_TOKENS],
            [f"-{SUM_INPUT_TOKENS}"],
            MAX_SAMPLED_CONVERSATIONS,
            Referrer.API_AI_PROMPT_CACHE_CONVERSATIONS,
        )
        return [
            conversation_id
            for row in rows
            if (conversation_id := _optional(row.get(CONVERSATION_ID)))
        ]

    @traces.trace
    def _fetch_calls(
        self, snuba_params: SnubaParams, base_filter: str, conversation_ids: list[str]
    ) -> list[Call]:
        conversation_filter = build_escaped_term_filter(CONVERSATION_ID, conversation_ids)
        rows = self._run(
            snuba_params,
            f"{base_filter} {conversation_filter}",
            [
                CONVERSATION_ID,
                "project.id",
                "precise.start_ts",
                *GROUP_COLUMNS,
                INPUT_TOKENS,
                CACHE_READ_TOKENS,
                CACHE_WRITE_TOKENS,
            ],
            [CONVERSATION_ID, "precise.start_ts"],
            len(conversation_ids) * MAX_CALLS_PER_CONVERSATION,
            Referrer.API_AI_PROMPT_CACHE_CALLS,
            limit_by=LimitBy(columns=[CONVERSATION_ID], limit=MAX_CALLS_PER_CONVERSATION),
        )
        return [
            Call(
                conversation_id=conversation_id,
                project_id=_project_id(row),
                start=timestamp_to_float(row.get("precise.start_ts")),
                key=_group_key(row),
                input_tokens=_tokens(row, INPUT_TOKENS),
                cache_read_tokens=_tokens(row, CACHE_READ_TOKENS),
                cache_write_tokens=_tokens(row, CACHE_WRITE_TOKENS),
            )
            for row in rows
            if (conversation_id := _optional(row.get(CONVERSATION_ID)))
        ]

    def _build_rows(
        self,
        snuba_params: SnubaParams,
        analysis: Analysis,
        group_inputs: Mapping[GroupKey, float],
    ) -> list[PromptCacheRow]:
        assert snuba_params.start and snuba_params.end
        window_days = max((snuba_params.end - snuba_params.start) / timedelta(days=1), 1 / 24)
        sampled_input = sum(group.input_tokens for group in analysis.groups.values())
        overall_scale = (sum(group_inputs.values()) / sampled_input) if sampled_input else 1.0

        def monthly(key: GroupKey, group: GroupTotals, value: float) -> float:
            total_input = group_inputs.get(key)
            scale = (
                total_input / group.input_tokens
                if total_input and group.input_tokens
                else overall_scale
            )
            return value * max(scale, 1.0) * DAYS_PER_MONTH / window_days

        rows: list[PromptCacheRow] = []
        for key, group in analysis.groups.items():
            if group.wasted <= 0 and group.extended_ttl_savings <= 0:
                continue
            policy = cache_policy(key.provider, key.model)
            top = sorted(group.wasted_by_conversation.items(), key=lambda item: -item[1])
            rows.append(
                {
                    "provider": key.provider,
                    "model": key.model,
                    "agent": key.agent,
                    "callSite": (
                        {"filePath": key.code_file_path, "function": key.code_function}
                        if key.code_file_path or key.code_function
                        else None
                    ),
                    "ttlSeconds": int(policy.ttl.total_seconds()) if policy else None,
                    "calls": group.calls,
                    "conversations": len(group.conversations),
                    "expiredRewrites": group.expired_rewrites,
                    "prefixChanges": group.prefix_changes,
                    "wastedUsd": group.wasted,
                    "warmingCostUsd": group.warming_cost,
                    "warmingSavingsUsd": group.warming_savings,
                    "extendedTtlSavingsUsd": group.extended_ttl_savings,
                    "monthlyWastedUsd": monthly(key, group, group.wasted),
                    "monthlyWarmingSavingsUsd": monthly(key, group, group.warming_savings),
                    "monthlyExtendedTtlSavingsUsd": monthly(key, group, group.extended_ttl_savings),
                    "topConversations": [
                        {
                            "conversationId": conversation_id,
                            "projectId": None if project_id is None else str(project_id),
                            "wastedUsd": wasted,
                        }
                        for (conversation_id, project_id), wasted in top[:MAX_TOP_CONVERSATIONS]
                    ],
                }
            )
        rows.sort(key=lambda row: -row["monthlyWastedUsd"])
        return rows[:MAX_ROWS]
