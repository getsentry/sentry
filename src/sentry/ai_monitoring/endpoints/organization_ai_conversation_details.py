import logging
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Annotated, Any, NotRequired, TypedDict

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry import features
from sentry.ai_monitoring.conversation_aggregates import (
    CONVERSATION_AGGREGATE_COLUMNS,
    AIConversationAggregates,
    parse_conversation_aggregates,
)
from sentry.ai_monitoring.conversation_titles import fetch_conversation_title
from sentry.ai_monitoring.utils import (
    MAX_RETENTION_DAYS,
    ConversationProject,
    get_conversation_url,
    get_time_range_error,
    serialize_conversation_project,
    timestamp_to_float,
)
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.paginator import GenericOffsetPaginator
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.ai_conversation_examples import AIConversationExamples
from sentry.apidocs.formats import Url, absolute_url
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, OrganizationParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.search.eap.constants import META_ATTRIBUTE_PREFIX
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.spans.attributes import SPAN_ATTRIBUTE_DEFINITIONS, SPAN_VIRTUAL_CONTEXTS
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.referrer import Referrer
from sentry.snuba.rpc_dataset_common import TableQuery
from sentry.snuba.spans_rpc import Spans
from sentry.snuba.trace import SpanIssueMeta, get_issues_by_span_for_traces
from sentry.utils import json, metrics
from sentry.utils.dates import parse_stats_period

logger = logging.getLogger(__name__)

type SpanRow = dict[str, Any]
type SpanKey = tuple[str, str]

MAX_PARENT_REPAIR_DEPTH = 5
MAX_MODEL_USAGE_ROWS = 100
# One long-running trace can carry unrelated conversations, so cap both lookups.
MAX_CONVERSATION_TRACES = 100
MAX_RELATED_CONVERSATIONS = 20

MODEL_USAGE_COLUMNS = [
    "gen_ai.request.model",
    "gen_ai.response.model",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.input_tokens) as input_cost",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.output_tokens) as output_cost",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.cache_read.input_tokens) as cache_read_cost",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.cache_creation.input_tokens) as cache_write_cost",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.reasoning.output_tokens) as reasoning_cost",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.usage.cache_read.input_tokens) as cache_read_tokens",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.usage.cache_creation.input_tokens) as cache_write_tokens",
    "sum_if(`gen_ai.operation.type:ai_client`,gen_ai.usage.reasoning.output_tokens) as reasoning_tokens",
]

_WIDENING_STEPS = [timedelta(days=7), timedelta(days=14), timedelta(days=MAX_RETENTION_DAYS)]

AI_CONVERSATION_ID_PARAM = OpenApiParameter(
    name="conversation_id",
    location="path",
    required=True,
    type=str,
    description="Conversation ID recorded in `gen_ai.conversation.id`.",
)

AI_CONVERSATION_DETAILS_PER_PAGE_PARAM = OpenApiParameter(
    name="per_page",
    location="query",
    required=False,
    type=int,
    description="Number of spans to return per page. Defaults to 100; maximum is 1,000.",
)

PARENT_SPAN_ATTRIBUTES = [
    "span_id",
    "trace",
    "parent_span",
    "gen_ai.operation.type",
    "gen_ai.conversation.id",
]

AI_CONVERSATION_ATTRIBUTES = [
    "span_id",
    "trace",
    "parent_span",
    "precise.start_ts",
    "precise.finish_ts",
    "project",
    "project.id",
    "span.op",
    "span.status",
    "span.description",
    "span.name",
    "span.duration",
    "transaction",
    "is_transaction",
    "gen_ai.conversation.id",
    "gen_ai.cost.total_tokens",
    "gen_ai.operation.name",
    "gen_ai.operation.type",
    "gen_ai.memory.store.id",
    "gen_ai.memory.query.text",
    "gen_ai.memory.record.id",
    "gen_ai.memory.record.count",
    "gen_ai.memory.records",
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "gen_ai.system_instructions",
    "gen_ai.tool.definitions",
    "gen_ai.response.object",
    "gen_ai.tool.name",
    "gen_ai.tool.call.arguments",
    "gen_ai.tool.call.result",
    "gen_ai.tool.call.result.size",
    "anthropic.tool_result.content",
    "gen_ai.embeddings.input",
    "gen_ai.usage.cache_creation.input_tokens",
    "gen_ai.usage.cache_read.input_tokens",
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.input_tokens.cached",
    "gen_ai.usage.input_tokens.cache_write",
    "gen_ai.usage.output_tokens",
    "gen_ai.usage.output_tokens.reasoning",
    "gen_ai.usage.reasoning.output_tokens",
    "gen_ai.usage.total_tokens",
    "gen_ai.request.model",
    "gen_ai.response.model",
    "gen_ai.agent.name",
    "origin",
    "user.id",
    "user.email",
    "user.username",
    "user.ip",
]


def _get_meta_columns() -> dict[str, str]:
    """
    Returns the columns to select for the PII scrubbing meta of the attributes the
    endpoint returns, mapped to those attributes.

    When Relay scrubs an attribute, it records what it changed in a separate
    attribute, the meta. For `user.email`, stored as `sentry.user.email`, that's
    `sentry._meta.fields.attributes.sentry.user.email`, so this maps
    `tags[sentry._meta.fields.attributes.sentry.user.email,string]` to `user.email`.
    """
    columns = {}
    for attribute in AI_CONVERSATION_ATTRIBUTES:
        # Virtual columns, like `project`, are derived at query time, so Relay never
        # scrubs them and they have no meta. Selecting one would only add an empty
        # column to every query.
        if attribute in SPAN_VIRTUAL_CONTEXTS:
            continue
        # Look up the public name, like `user.email`, to get its stored name and type.
        definition = SPAN_ATTRIBUTE_DEFINITIONS.get(attribute)
        # Only strings can hold replacement texts, so skip numbers and booleans.
        if definition is not None and definition.search_type != "string":
            continue
        # Undefined attributes are stored as strings under their own name.
        internal_name = definition.internal_name if definition else attribute
        # The resolver only knows the public names in `SPAN_ATTRIBUTE_DEFINITIONS`, and
        # meta attributes have none. `tags[<name>,<type>]` selects any attribute by its
        # stored name instead. EAP stores attributes separately per value type, so
        # the type tells it where to read: meta is a JSON string. The `tags` syntax is a
        # leftover from querying event tags; it isn't specific to tags.
        # The column is the key, as result rows come back keyed by the selected column.
        columns[f"tags[{META_ATTRIBUTE_PREFIX}.{internal_name},string]"] = attribute
    return columns


META_COLUMNS = _get_meta_columns()


def _build_conversation_query(conversation_id: str) -> str:
    conversation_filter = build_escaped_term_filter("gen_ai.conversation.id", [conversation_id])
    return f"{conversation_filter} has:gen_ai.operation.type"


def _move_meta_columns(spans: Sequence[SpanRow]) -> None:
    for span in spans:
        meta: dict[str, Any] = {}
        for column, attribute in META_COLUMNS.items():
            value = span.pop(column, None)
            if not value:
                continue
            # Relay stores the meta as a JSON string; key it by the public name.
            try:
                meta[attribute] = json.loads(value)
            except json.JSONDecodeError:
                continue
        span["meta"] = meta


class AIConversationModelUsage(TypedDict):
    model: Annotated[str | None, ApiDescription("Name of the model")]
    llmCalls: Annotated[int, ApiDescription("Number of LLM calls to the model")]
    inputTokens: Annotated[
        int, ApiDescription("Number of input tokens, including cache-read and cache-write tokens")
    ]
    outputTokens: Annotated[int, ApiDescription("Number of output tokens")]
    totalTokens: Annotated[int, ApiDescription("Total number of tokens")]
    cacheReadTokens: Annotated[int, ApiDescription("Number of input tokens read from the cache")]
    cacheWriteTokens: Annotated[int, ApiDescription("Number of input tokens written to the cache")]
    reasoningTokens: Annotated[int, ApiDescription("Number of reasoning tokens")]
    inputCost: Annotated[
        float, ApiDescription("Cost of input tokens, including cache-read and cache-write costs")
    ]
    outputCost: Annotated[float, ApiDescription("Cost of output tokens, including reasoning cost")]
    cacheReadCost: Annotated[float, ApiDescription("Cost of cache-read tokens")]
    cacheWriteCost: Annotated[float, ApiDescription("Cost of cache-write tokens")]
    reasoningCost: Annotated[float, ApiDescription("Cost of reasoning tokens")]
    totalCost: Annotated[float, ApiDescription("Total cost")]


class AIConversationStats(AIConversationAggregates):
    cacheReadTokens: Annotated[int, ApiDescription("Number of input tokens read from the cache")]
    cacheWriteTokens: Annotated[int, ApiDescription("Number of input tokens written to the cache")]
    errorToolNames: Annotated[
        list[str], ApiDescription("Names of the tools used by spans with errors")
    ]
    reasoningTokens: Annotated[int, ApiDescription("Number of reasoning tokens")]
    cacheReadCost: Annotated[float, ApiDescription("Cost of cache-read tokens")]
    cacheWriteCost: Annotated[float, ApiDescription("Cost of cache-write tokens")]
    reasoningCost: Annotated[float, ApiDescription("Cost of reasoning tokens")]
    usageByModel: Annotated[
        list[AIConversationModelUsage], ApiDescription("Token usage and cost per model")
    ]


class AIConversationTrace(TypedDict):
    traceId: Annotated[str, ApiDescription("ID of the trace")]
    startTimestamp: Annotated[
        int,
        ApiDescription(
            "When the trace's first AI span in the conversation started, as a Unix timestamp "
            "in milliseconds"
        ),
    ]
    endTimestamp: Annotated[
        int,
        ApiDescription(
            "When the trace's last AI span in the conversation finished, as a Unix timestamp "
            "in milliseconds"
        ),
    ]
    errors: Annotated[
        int,
        ApiDescription(
            "Number of the trace's AI spans in the conversation whose status isn't ok, "
            "cancelled or unknown"
        ),
    ]


class AIConversationTraces(TypedDict):
    traces: list[AIConversationTrace]
    hasMoreTraces: bool


class AIConversationQueryResult(TypedDict):
    # GenericOffsetPaginator requires the paginated list under this key.
    data: list[SpanRow]
    stats: AIConversationStats | None
    # Only set on the first page.
    traces: AIConversationTraces | None


class AIConversationDetailsResponse(TypedDict):
    """Span page plus conversation-level metadata."""

    conversationId: Annotated[str, ApiDescription("ID of the conversation")]
    title: Annotated[
        str | None, ApiDescription("Stored title of the conversation. Null when it has none yet")
    ]
    projects: Annotated[
        list[ConversationProject], ApiDescription("Projects the conversation's spans belong to")
    ]
    webUrl: Annotated[Url, ApiDescription("URL of the conversation in Sentry")]
    spans: Annotated[
        list[dict[str, Any]],
        ApiDescription("Spans recorded for the conversation, in start-time order"),
    ]
    stats: Annotated[
        AIConversationStats | None,
        ApiDescription("Aggregate stats for the conversation. Only returned on the first page"),
    ]
    traces: NotRequired[
        Annotated[
            list[AIConversationTrace],
            ApiDescription(
                "Traces the conversation's spans belong to, in start-time order, with up to "
                f"{MAX_CONVERSATION_TRACES} traces. Only returned on the first page"
            ),
        ]
    ]
    hasMoreTraces: NotRequired[
        Annotated[
            bool,
            ApiDescription(
                f"Whether the conversation spans more than {MAX_CONVERSATION_TRACES} traces. "
                "Only returned on the first page"
            ),
        ]
    ]
    relatedConversationIds: NotRequired[
        Annotated[
            list[str],
            ApiDescription(
                "IDs of other conversations recorded in the same traces, such as sub-agents. "
                "Only returned on the first page"
            ),
        ]
    ]


def _parse_grouped_stats(rows: Sequence[Mapping[str, Any]]) -> AIConversationStats:
    conversation_stats = parse_conversation_aggregates({})
    error_tool_names: set[str] = set()
    tool_names: set[str] = set()
    usage_by_model: dict[str | None, AIConversationModelUsage] = {}
    # Model columns group query rows, so fold each pair back into conversation totals.
    for row in rows:
        model_pair_stats = parse_conversation_aggregates(row)
        llm_calls = model_pair_stats["llmCalls"]
        conversation_stats["generationDuration"] += model_pair_stats["generationDuration"]
        conversation_stats["inputTokens"] += model_pair_stats["inputTokens"]
        conversation_stats["llmCalls"] += llm_calls
        conversation_stats["outputTokens"] += model_pair_stats["outputTokens"]
        conversation_stats["toolCalls"] += model_pair_stats["toolCalls"]
        conversation_stats["toolErrors"] += model_pair_stats["toolErrors"]
        conversation_stats["totalCost"] += model_pair_stats["totalCost"]
        conversation_stats["totalTokens"] += model_pair_stats["totalTokens"]
        conversation_stats["errors"] += model_pair_stats["errors"]
        error_tool_names.update(row.get("error_tool_names") or [])
        tool_names.update(model_pair_stats["toolNames"])

        start_timestamp = model_pair_stats["startTimestamp"]
        if start_timestamp and (
            not conversation_stats["startTimestamp"]
            or start_timestamp < conversation_stats["startTimestamp"]
        ):
            conversation_stats["startTimestamp"] = start_timestamp
        conversation_stats["endTimestamp"] = max(
            conversation_stats["endTimestamp"], model_pair_stats["endTimestamp"]
        )

        if llm_calls == 0:
            continue

        model = row.get("gen_ai.response.model") or row.get("gen_ai.request.model")
        usage = usage_by_model.setdefault(
            model,
            {
                "model": model,
                "llmCalls": 0,
                "inputTokens": 0,
                "outputTokens": 0,
                "totalTokens": 0,
                "cacheReadTokens": 0,
                "cacheWriteTokens": 0,
                "reasoningTokens": 0,
                "inputCost": 0,
                "outputCost": 0,
                "cacheReadCost": 0.0,
                "cacheWriteCost": 0.0,
                "reasoningCost": 0.0,
                "totalCost": 0,
            },
        )
        usage["llmCalls"] += llm_calls
        usage["inputTokens"] += model_pair_stats["inputTokens"]
        usage["outputTokens"] += model_pair_stats["outputTokens"]
        usage["totalTokens"] += model_pair_stats["totalTokens"]
        usage["cacheReadTokens"] += int(row.get("cache_read_tokens") or 0)
        usage["cacheWriteTokens"] += int(row.get("cache_write_tokens") or 0)
        usage["reasoningTokens"] += int(row.get("reasoning_tokens") or 0)
        usage["inputCost"] += float(row.get("input_cost") or 0)
        usage["outputCost"] += float(row.get("output_cost") or 0)
        usage["cacheReadCost"] += float(row.get("cache_read_cost") or 0)
        usage["cacheWriteCost"] += float(row.get("cache_write_cost") or 0)
        usage["reasoningCost"] += float(row.get("reasoning_cost") or 0)
        usage["totalCost"] += model_pair_stats["totalCost"]

    conversation_stats["toolNames"] = sorted(
        tool_names, key=lambda name: (name not in error_tool_names, name)
    )
    sorted_usage = sorted(
        usage_by_model.values(),
        key=lambda usage: (-usage["totalTokens"], usage["model"] or ""),
    )
    return {
        **conversation_stats,
        "cacheReadTokens": sum(usage["cacheReadTokens"] for usage in sorted_usage),
        "cacheWriteTokens": sum(usage["cacheWriteTokens"] for usage in sorted_usage),
        "errorToolNames": sorted(error_tool_names),
        "reasoningTokens": sum(usage["reasoningTokens"] for usage in sorted_usage),
        "cacheReadCost": sum(usage["cacheReadCost"] for usage in sorted_usage),
        "cacheWriteCost": sum(usage["cacheWriteCost"] for usage in sorted_usage),
        "reasoningCost": sum(usage["reasoningCost"] for usage in sorted_usage),
        "usageByModel": sorted_usage,
    }


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class OrganizationAIConversationDetailsEndpoint(OrganizationEventsEndpointBase):
    publish_status = {"GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL}
    owner = ApiOwner.AGENT_TRACING

    @extend_schema(
        operation_id="retrieveOrganizationAIConversation",
        summary="Retrieve an Organization's AI Conversation",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            AI_CONVERSATION_ID_PARAM,
            OrganizationParams.PROJECT,
            GlobalParams.ENVIRONMENT,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            CursorQueryParam,
            AI_CONVERSATION_DETAILS_PER_PAGE_PARAM,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "RetrieveOrganizationAIConversationResponse", AIConversationDetailsResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=AIConversationExamples.RETRIEVE_AI_CONVERSATION,
    )
    def get(
        self, request: Request, organization: Organization, conversation_id: str
    ) -> Response[AIConversationDetailsResponse] | Response[DetailResponse] | Response[None]:
        """Return spans recorded for one AI conversation in start-time order.

        Message, tool, and response attributes contain their recorded string values.
        `stats.errors` counts AI spans whose status is not `ok`, `cancelled`, or `unknown`,
        and `traces[].errors` counts them per trace, so the trace counts add up to it.
        `stats.errorToolNames` lists tools used by those spans.
        `stats.inputTokens` includes cache-read and cache-write tokens. In `stats.usageByModel`,
        `inputCost` includes cache-read and cache-write costs, and `outputCost` includes
        reasoning cost. These cost breakdowns are not added to `totalCost`.
        Stats and traces are returned on the first page only. Without an explicit range,
        Sentry widens the search to the last 30 days. Ranges that reach further back,
        including a `statsPeriod` longer than 30 days, return a 400. A missing conversation
        returns an empty `spans` list.
        """
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)

        now = timezone.now()
        if time_range_error := get_time_range_error(request, snuba_params, now):
            return Response(DetailResponse(detail=time_range_error), status=400)
        has_explicit_range = request.GET.get("start") or request.GET.get("end")

        include_related = features.has(
            "organizations:gen-ai-related-conversations", organization, actor=request.user
        )
        include_traces = features.has(
            "organizations:gen-ai-conversation-trace-navigation", organization, actor=request.user
        )

        with handle_query_errors():
            if has_explicit_range:
                resolved_params = snuba_params
            else:
                resolved_params = self._resolve_time_window(
                    snuba_params, request.GET.get("statsPeriod"), now, conversation_id
                )

            def data_fn(offset: int, limit: int) -> AIConversationQueryResult:
                return self._fetch_spans_and_aggregates(
                    resolved_params,
                    conversation_id,
                    offset,
                    limit,
                    fetch_traces=include_traces or include_related,
                )

            def on_results(
                query_result: AIConversationQueryResult,
            ) -> AIConversationDetailsResponse:
                spans = query_result["data"]
                self._repair_parent_links(spans, resolved_params, conversation_id)
                self._annotate_issues(spans, resolved_params, organization)
                # Treat conversations as single-project for now. Multi-project conversations are
                # an edge case, so this response exposes only one of their projects.
                project_id = next(
                    (value for span in spans if isinstance(value := span.get("project.id"), int)),
                    None,
                )
                projects_by_id = {project.id: project for project in resolved_params.projects}
                project = projects_by_id.get(project_id) if project_id is not None else None
                response: AIConversationDetailsResponse = {
                    "conversationId": conversation_id,
                    "title": self._resolve_title(conversation_id, spans, organization),
                    "projects": [serialize_conversation_project(project)] if project else [],
                    "webUrl": absolute_url(
                        get_conversation_url(organization, conversation_id, project_id)
                    ),
                    "spans": spans,
                    "stats": query_result["stats"],
                }
                conversation_traces = query_result["traces"]
                if conversation_traces is not None:
                    if include_traces:
                        response["traces"] = conversation_traces["traces"]
                        response["hasMoreTraces"] = conversation_traces["hasMoreTraces"]
                    if include_related:
                        response["relatedConversationIds"] = self._fetch_related_conversation_ids(
                            resolved_params,
                            conversation_id,
                            [trace["traceId"] for trace in conversation_traces["traces"]],
                            organization,
                        )
                return response

            return self.paginate(
                request=request,
                paginator=GenericOffsetPaginator(data_fn=data_fn),
                on_results=on_results,
                default_per_page=100,
                max_per_page=1000,
            )

    def _resolve_time_window(
        self,
        base_params: SnubaParams,
        stats_period: str | None,
        now: datetime,
        conversation_id: str,
    ) -> SnubaParams:
        """Probe progressively older, non-overlapping windows for the conversation."""
        candidates = self._build_widening_params(base_params, stats_period, now)
        probe_end = now
        for candidate in candidates:
            assert candidate.start is not None
            probe_params = replace(candidate, end=probe_end)
            if self._conversation_exists(probe_params, conversation_id):
                return candidate
            probe_end = candidate.start
        return candidates[-1]

    def _build_widening_params(
        self, base_params: SnubaParams, stats_period: str | None, now: datetime
    ) -> list[SnubaParams]:
        max_retention = timedelta(days=MAX_RETENTION_DAYS)
        requested_delta: timedelta | None = (
            parse_stats_period(stats_period) if stats_period else None
        )

        steps: list[timedelta] = []
        if requested_delta and requested_delta < max_retention:
            steps.append(requested_delta)
        for step in _WIDENING_STEPS:
            if not steps or step > steps[-1]:
                steps.append(step)

        return [replace(base_params, start=now - delta, end=now) for delta in steps]

    @traces.trace
    def _resolve_title(
        self,
        conversation_id: str,
        spans: Sequence[Mapping[str, Any]],
        organization: Organization,
    ) -> str | None:
        """Stored title for this conversation, or None when there is none yet.

        Titles are keyed per project, so they are looked up against the projects of the
        spans on this page; a conversation id titled in several projects can therefore
        report a different title on a later page. Best-effort: a failed lookup must not
        break listing the spans.
        """
        project_ids = {
            project_id for span in spans if isinstance(project_id := span.get("project.id"), int)
        }
        if not project_ids:
            return None

        try:
            stored_title = fetch_conversation_title(conversation_id, project_ids)
        except Exception:
            logger.exception(
                "Failed to resolve title for AI conversation",
                extra={"organization_id": organization.id},
            )
            return None

        return stored_title.title if stored_title else None

    @traces.trace
    def _annotate_issues(
        self,
        spans: list[SpanRow],
        snuba_params: SnubaParams,
        organization: Organization,
    ) -> None:
        """Attach linked error/occurrence issues to each span, keyed by span id.

        Best-effort: a failure to resolve issues must not break listing the conversation
        spans, so each span always ends up with ``errors``/``occurrences`` arrays.
        """
        for span in spans:
            span.setdefault("errors", [])
            span.setdefault("occurrences", [])

        if not spans:
            return

        span_meta_by_id: dict[str, SpanIssueMeta] = {}
        trace_ids: list[str] = []
        for span in spans:
            span_id = span.get("span_id")
            if not span_id:
                continue
            span_meta_by_id[span_id] = SpanIssueMeta(
                start_timestamp=span.get("precise.start_ts", 0.0),
                end_timestamp=span.get("precise.finish_ts", 0.0),
                project_slug=span.get("project", ""),
                transaction=span.get("transaction", ""),
            )
            trace = span.get("trace")
            if trace:
                trace_ids.append(trace)

        if not trace_ids:
            return

        try:
            issues_by_span = get_issues_by_span_for_traces(
                snuba_params=snuba_params,
                trace_ids=trace_ids,
                organization=organization,
                referrer=Referrer.API_AI_CONVERSATION_DETAILS_ISSUES.value,
                span_meta_by_id=span_meta_by_id,
            )
        except Exception:
            logger.exception(
                "Failed to resolve issues for AI conversation spans",
                extra={"organization_id": organization.id},
            )
            return

        for span in spans:
            bucket = issues_by_span.get(span.get("span_id", ""))
            if bucket:
                span["errors"] = bucket["errors"]
                span["occurrences"] = bucket["occurrences"]

    def _is_gen_ai_span(self, span: Mapping[str, Any]) -> bool:
        return bool(span.get("gen_ai.operation.type"))

    def _span_key(self, span: Mapping[str, Any], id_field: str = "span_id") -> SpanKey | None:
        trace_id = span.get("trace")
        span_id = span.get(id_field)
        if not isinstance(trace_id, str) or not isinstance(span_id, str) or not span_id:
            return None
        return trace_id, span_id

    def _fetch_parent_spans(
        self,
        snuba_params: SnubaParams,
        parent_keys: Collection[SpanKey],
    ) -> dict[SpanKey, SpanRow]:
        if not parent_keys:
            return {}

        requested_keys = set(parent_keys)
        parent_ids_by_trace: defaultdict[str, list[str]] = defaultdict(list)
        for trace_id, span_id in sorted(requested_keys):
            parent_ids_by_trace[trace_id].append(span_id)

        query_string = " OR ".join(
            f"({build_escaped_term_filter('trace', [trace_id])} "
            f"{build_escaped_term_filter('span_id', span_ids)})"
            for trace_id, span_ids in parent_ids_by_trace.items()
        )
        result = Spans.run_table_query(
            params=snuba_params,
            query_string=query_string,
            selected_columns=PARENT_SPAN_ATTRIBUTES,
            orderby=[],
            offset=0,
            limit=len(requested_keys),
            referrer=Referrer.API_AI_CONVERSATION_DETAILS.value,
            config=SearchResolverConfig(auto_fields=False),
            sampling_mode="HIGHEST_ACCURACY",
        )

        return {
            key: row
            for row in result.get("data", [])
            if (key := self._span_key(row)) in requested_keys
        }

    @traces.trace
    def _repair_parent_links(
        self, spans: list[SpanRow], snuba_params: SnubaParams, conversation_id: str
    ) -> None:
        anchors: set[SpanKey] = set()
        for span in spans:
            if span.get("gen_ai.conversation.id") != conversation_id or not self._is_gen_ai_span(
                span
            ):
                continue
            if (key := self._span_key(span)) is not None:
                anchors.add(key)

        pending: dict[SpanKey, tuple[SpanRow, SpanKey, set[SpanKey]]] = {}
        for span in spans:
            child_key = self._span_key(span)
            parent_key = self._span_key(span, "parent_span")
            if (
                child_key is not None
                and parent_key is not None
                and parent_key != child_key
                and parent_key not in anchors
                and span.get("gen_ai.conversation.id") == conversation_id
                and self._is_gen_ai_span(span)
            ):
                pending[child_key] = (span, parent_key, {child_key})

        cache = {key: span for span in spans if (key := self._span_key(span)) is not None}
        fetched_keys: set[SpanKey] = set()
        for depth in range(1, MAX_PARENT_REPAIR_DEPTH + 1):
            if not pending:
                break

            missing_keys = (
                {parent_key for _, parent_key, _ in pending.values()} - cache.keys() - fetched_keys
            )
            fetched_keys.update(missing_keys)
            try:
                cache.update(self._fetch_parent_spans(snuba_params, missing_keys))
            except Exception:
                logger.exception("Failed to repair AI conversation span parents")
                return
            next_pending: dict[SpanKey, tuple[SpanRow, SpanKey, set[SpanKey]]] = {}

            for child_key, (child, parent_key, visited) in pending.items():
                parent = cache.get(parent_key)
                if parent is None:
                    continue

                repair_depth = depth
                if parent.get("gen_ai.conversation.id") == conversation_id and self._is_gen_ai_span(
                    parent
                ):
                    ancestor_key = parent_key
                else:
                    next_ancestor_key = self._span_key(parent, "parent_span")
                    repair_depth += 1
                    visited = visited | {parent_key}
                    if next_ancestor_key is None or next_ancestor_key in visited:
                        continue
                    if repair_depth > MAX_PARENT_REPAIR_DEPTH:
                        metrics.incr("ai_monitoring.conversation_details.parent_repair_max_depth")
                        continue
                    if next_ancestor_key not in anchors:
                        next_pending[child_key] = (child, next_ancestor_key, visited)
                        continue
                    ancestor_key = next_ancestor_key

                if child.get("parent_span") != ancestor_key[1]:
                    child["parent_span"] = ancestor_key[1]
                    metrics.distribution(
                        "ai_monitoring.conversation_details.parent_repair_depth", repair_depth
                    )

            pending = next_pending

    @traces.trace
    def _fetch_related_conversation_ids(
        self,
        snuba_params: SnubaParams,
        conversation_id: str,
        trace_ids: Sequence[str],
        organization: Organization,
    ) -> list[str]:
        """IDs of other conversations with spans in the conversation's traces.

        Best-effort: a failed lookup must not break listing the conversation spans.

        Records the lookup's inputs and outcome on its span, so its duration can be
        broken down by how many traces it scanned and over what time window.
        """
        span = traces.get_current_span()
        if span:
            span.set_attributes(
                {
                    "ai_conversations.related.trace_count": len(trace_ids),
                    "ai_conversations.related.traces_capped": len(trace_ids)
                    >= MAX_CONVERSATION_TRACES,
                    "ai_conversations.related.window_days": snuba_params.date_range.total_seconds()
                    / 86400,
                }
            )
        metrics.distribution(
            "ai_monitoring.conversation_details.related_traces_scanned", len(trace_ids)
        )
        related_ids = (
            self._query_related_conversation_ids(
                snuba_params, conversation_id, trace_ids, organization
            )
            if trace_ids
            else []
        )
        if span:
            span.set_attribute("ai_conversations.related.lookup_failed", related_ids is None)
        if related_ids is None:
            return []
        if span:
            span.set_attributes(
                {
                    "ai_conversations.related.conversation_count": len(related_ids),
                    "ai_conversations.related.conversations_capped": len(related_ids)
                    >= MAX_RELATED_CONVERSATIONS,
                }
            )
        metrics.distribution(
            "ai_monitoring.conversation_details.related_conversations_returned",
            len(related_ids),
        )
        return related_ids

    def _query_related_conversation_ids(
        self,
        snuba_params: SnubaParams,
        conversation_id: str,
        trace_ids: Sequence[str],
        organization: Organization,
    ) -> list[str] | None:
        """Returns None when the lookup fails."""
        query_string = (
            f"{build_escaped_term_filter('trace', trace_ids)} "
            f"!{build_escaped_term_filter('gen_ai.conversation.id', [conversation_id])} "
            "has:gen_ai.conversation.id has:gen_ai.operation.type"
        )
        try:
            with metrics.timer("ai_monitoring.conversation_details.related_lookup"):
                result = Spans.run_table_query(
                    params=snuba_params,
                    query_string=query_string,
                    selected_columns=["gen_ai.conversation.id", "min(timestamp)"],
                    orderby=["min(timestamp)", "gen_ai.conversation.id"],
                    offset=0,
                    limit=MAX_RELATED_CONVERSATIONS,
                    referrer=Referrer.API_AI_CONVERSATION_DETAILS_RELATED.value,
                    config=SearchResolverConfig(auto_fields=False),
                    sampling_mode="HIGHEST_ACCURACY",
                )
        except Exception:
            logger.exception(
                "Failed to resolve related AI conversations",
                extra={"organization_id": organization.id},
            )
            return None

        return [
            related_id
            for row in result.get("data", [])
            if (related_id := row.get("gen_ai.conversation.id"))
        ]

    @traces.trace
    def _fetch_spans_and_aggregates(
        self,
        snuba_params: SnubaParams,
        conversation_id: str,
        offset: int,
        limit: int,
        fetch_traces: bool = False,
    ) -> AIConversationQueryResult:
        query_string = _build_conversation_query(conversation_id)
        resolver = Spans.get_resolver(
            snuba_params,
            SearchResolverConfig(
                auto_fields=True,
                disable_aggregate_extrapolation=True,
                fields_acl=FieldsACL(functions={"collect_unique_if"}),
            ),
        )
        queries = [
            TableQuery(
                name="spans",
                query_string=query_string,
                selected_columns=[*AI_CONVERSATION_ATTRIBUTES, *META_COLUMNS],
                orderby=["precise.start_ts", "span_id"],
                offset=offset,
                limit=limit,
                referrer=Referrer.API_AI_CONVERSATION_DETAILS.value,
                sampling_mode="HIGHEST_ACCURACY",
                resolver=resolver,
            )
        ]
        if offset == 0:
            queries.append(
                TableQuery(
                    name="aggregates",
                    query_string=query_string,
                    selected_columns=[
                        *CONVERSATION_AGGREGATE_COLUMNS,
                        *MODEL_USAGE_COLUMNS,
                        "collect_unique_if(`gen_ai.operation.type:tool has:span.status !span.status:[ok,cancelled,unknown]`,gen_ai.tool.name) as error_tool_names",
                    ],
                    orderby=None,
                    offset=0,
                    # 100 model pairs is enough today. Paginate this grouped query if real
                    # conversations approach the limit.
                    limit=MAX_MODEL_USAGE_ROWS,
                    referrer=Referrer.API_AI_CONVERSATION_DETAILS.value,
                    sampling_mode="HIGHEST_ACCURACY",
                    resolver=resolver,
                )
            )
        if offset == 0 and fetch_traces:
            queries.append(
                TableQuery(
                    name="traces",
                    query_string=query_string,
                    selected_columns=[
                        "trace",
                        "min(precise.start_ts)",
                        "max(precise.finish_ts)",
                        "failure_count() as errors",
                    ],
                    orderby=["min(precise.start_ts)", "trace"],
                    offset=0,
                    # One extra row tells whether there are more traces than returned.
                    limit=MAX_CONVERSATION_TRACES + 1,
                    referrer=Referrer.API_AI_CONVERSATION_DETAILS.value,
                    sampling_mode="HIGHEST_ACCURACY",
                    resolver=resolver,
                )
            )

        results = Spans.run_bulk_table_queries(queries, snuba_params.debug)
        aggregate_result = results.get("aggregates")
        stats: AIConversationStats | None = None
        if aggregate_result is not None:
            stats = _parse_grouped_stats(aggregate_result.get("data", []))
        spans = results["spans"].get("data", [])
        _move_meta_columns(spans)
        conversation_traces: AIConversationTraces | None = None
        if (trace_result := results.get("traces")) is not None:
            trace_rows = [row for row in trace_result.get("data", []) if row.get("trace")]
            conversation_traces = {
                "traces": [
                    {
                        "traceId": row["trace"],
                        "startTimestamp": int(
                            timestamp_to_float(row.get("min(precise.start_ts)")) * 1000
                        ),
                        "endTimestamp": int(
                            timestamp_to_float(row.get("max(precise.finish_ts)")) * 1000
                        ),
                        "errors": int(row.get("errors") or 0),
                    }
                    for row in trace_rows[:MAX_CONVERSATION_TRACES]
                ],
                "hasMoreTraces": len(trace_rows) > MAX_CONVERSATION_TRACES,
            }
        return {"data": spans, "stats": stats, "traces": conversation_traces}

    @traces.trace
    def _conversation_exists(self, snuba_params: SnubaParams, conversation_id: str) -> bool:
        result = Spans.run_table_query(
            params=snuba_params,
            query_string=_build_conversation_query(conversation_id),
            selected_columns=["span_id"],
            orderby=[],
            offset=0,
            limit=1,
            referrer=Referrer.API_AI_CONVERSATION_DETAILS.value,
            config=SearchResolverConfig(auto_fields=False),
            sampling_mode="HIGHEST_ACCURACY",
        )
        return bool(result.get("data"))
