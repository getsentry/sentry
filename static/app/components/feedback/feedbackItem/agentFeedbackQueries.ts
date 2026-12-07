import {
  SEARCH_GEN_AI__TOOL__NAME,
  SEARCH_MCP__METHOD__NAME,
  SEARCH_MCP__SESSION__ID,
  SEARCH_MCP__TOOL__NAME,
  SEARCH_USER__EMAIL,
  SEARCH_USER__ID,
  SEARCH_USER__IP_ADDRESS,
  SEARCH_USER__USERNAME,
} from '@sentry/conventions/attributes/search';
import {skipToken} from '@tanstack/react-query';

import {eventHasSyntheticTrace} from 'sentry/components/events/interfaces/performance/utils';
import type {Event} from 'sentry/types/event';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {EventsMetaType} from 'sentry/utils/discover/eventView';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {TraceItemDataset} from 'sentry/views/explore/types';

export const TOOL_CALL_LOOKBACK_MINUTES = 10;
export const TOOL_CALL_FIELDS = [
  SEARCH_GEN_AI__TOOL__NAME,
  SEARCH_MCP__TOOL__NAME,
  'span.status',
  'span.duration',
  'timestamp',
];
/** Explore names the tool once, in the description, instead of in both name attributes. */
export const TOOL_CALL_EXPLORE_FIELDS = [
  'span.description',
  'span.status',
  'span.duration',
  'timestamp',
];

export type AgentToolCall = {
  id: string;
  'span.duration': number | null;
  'span.status': string | null;
  timestamp: string;
  trace: string;
  [SEARCH_GEN_AI__TOOL__NAME]: string | null;
  [SEARCH_MCP__TOOL__NAME]: string | null;
};

function getAgentActivityUser(event: Event) {
  const userFields = [
    [SEARCH_USER__ID, event.user?.id],
    [SEARCH_USER__EMAIL, event.user?.email],
    [SEARCH_USER__USERNAME, event.user?.username],
    // Agents that never call `setUser()` are only known by their address.
    [SEARCH_USER__IP_ADDRESS, event.user?.ip_address],
  ] as const;
  for (const [key, value] of userFields) {
    if (value?.trim()) {
      return {key, value};
    }
  }
  return;
}

function getAgentActivityScope(event: Event) {
  const traceContext = event.contexts.trace;
  const trace = eventHasSyntheticTrace(event) ? undefined : traceContext?.trace_id;
  const session: unknown =
    event.tags.find(tag => tag.key === SEARCH_MCP__SESSION__ID)?.value ??
    traceContext?.data?.[SEARCH_MCP__SESSION__ID];
  if (typeof session === 'string' && session) {
    return {key: SEARCH_MCP__SESSION__ID, value: session, trace} as const;
  }

  const user = getAgentActivityUser(event);
  return user ? {...user, trace} : ({key: 'trace', value: trace, trace} as const);
}

export function getAgentToolCallSearch(event: Event) {
  const scope = getAgentActivityScope(event);
  const submittedAt = Date.parse(event.dateCreated ?? event.dateReceived);
  if (!Number.isFinite(submittedAt)) {
    return;
  }
  // The event time is cut to the second, which would drop the calls made in
  // the second before the report.
  const end = submittedAt + 1000;

  const search = new MutableSearch('span.op:mcp.server');
  search.addFilterValue(SEARCH_MCP__METHOD__NAME, 'tools/call');
  if (scope.value) {
    search.addFilterValue(scope.key, scope.value);
  }
  // Explore keeps the submission, which marks where the report was sent.
  const exploreQuery = search.formatString();
  const submissionSpanId = event.contexts.trace?.span_id;
  if (scope.trace && submissionSpanId && /^[a-f0-9]{16}$/i.test(submissionSpanId)) {
    search.addFilterValue('!span_id', submissionSpanId);
  }

  return {
    scope,
    start: new Date(submittedAt - TOOL_CALL_LOOKBACK_MINUTES * 60_000).toISOString(),
    end: new Date(end).toISOString(),
    submittedAt: new Date(submittedAt).toISOString(),
    query: search.formatString(),
    exploreQuery,
  };
}

export type AgentToolCallSearch = NonNullable<ReturnType<typeof getAgentToolCallSearch>>;

export function getCallToolName(call: AgentToolCall) {
  return call[SEARCH_GEN_AI__TOOL__NAME] || call[SEARCH_MCP__TOOL__NAME];
}

/** Span statuses other than `ok` that mark a call as failed. */
export function isFailedCall(status: string | null) {
  return !!status && status !== 'ok' && status !== 'unknown' && status !== 'unset';
}

export function getAgentToolCallsOptions({
  search,
  organizationSlug,
  projectId,
}: {
  organizationSlug: string;
  projectId: string;
  search: AgentToolCallSearch | undefined;
}) {
  return apiOptions.as<{data: AgentToolCall[]; meta?: EventsMetaType}>()(
    '/organizations/$organizationIdOrSlug/events/',
    {
      path: search?.scope.value ? {organizationIdOrSlug: organizationSlug} : skipToken,
      query: {
        dataset: TraceItemDataset.SPANS,
        project: projectId,
        end: search?.end,
        start: search?.start,
        field: ['id', 'trace', ...TOOL_CALL_FIELDS],
        per_page: 25,
        query: search?.query,
        referrer: 'api.explore.spans-samples-table',
        sort: '-timestamp',
      },
      staleTime: 60_000,
    }
  );
}

/**
 * The tool an agent reported on, from the `feedback.tool` tag or the `Tool:`
 * header the SDK writes above the report.
 */
export function getReportedTool(event: Event, message: string) {
  const tag = event.tags.find(({key}) => key === 'feedback.tool')?.value.trim();
  return tag || /^Task: .+\r?\nTool: (.+)\r?\n/.exec(message)?.[1]?.trim() || undefined;
}
