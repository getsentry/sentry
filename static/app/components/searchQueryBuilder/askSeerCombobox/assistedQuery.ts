import {uuid4} from '@sentry/core';

import {t} from 'sentry/locale';
import {apiFetch} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import type {
  AskSeerPollingResponse,
  AskSeerStrategy,
  QueryTokensProps,
  SeerRawResponse,
} from './types';

const AGENT = 'assisted_query';

interface AssistedQueryFeed {
  messages: Array<{
    content: Array<{
      type: string;
      structuredContent?: {assisted_query_result?: SeerRawResponse} | null;
    }>;
  }>;
  events?: Array<{
    type: 'run_completed' | 'run_failed' | 'run_cancelled';
    errorCode?: string | null;
  }>;
}

export async function startAssistedQuery(
  orgSlug: string,
  query: string,
  parameters: {
    crossEvent: boolean;
    projectIds: number[];
    strategy: AskSeerStrategy;
    timezone: string;
    transformationCapabilities: {datasets: string[]};
    metricContext?: unknown;
  }
) {
  const response = await fetchMutation<{conversation: {id: string}}>({
    method: 'POST',
    url: getApiUrl('/organizations/$organizationIdOrSlug/agents/$agent/conversations/', {
      path: {organizationIdOrSlug: orgSlug, agent: AGENT},
    }),
    data: {message: {content: [{type: 'text', text: query}]}, parameters},
    options: {headers: {'Idempotency-Key': uuid4()}},
  });
  return response.conversation?.id;
}

export function assistedQueryApiOptions<T extends QueryTokensProps>(
  orgSlug: string,
  conversationId: string
) {
  const options = apiOptions.as<AskSeerPollingResponse<T>>()(
    '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/messages/',
    {path: {organizationIdOrSlug: orgSlug, agent: AGENT, conversationId}, staleTime: 0}
  );

  return {
    ...options,
    queryFn: async () => {
      const {json, ...response} = await apiFetch<AssistedQueryFeed>(options);
      return {...response, json: {session: getSession<T>(json)}};
    },
  };
}

function getSession<T extends QueryTokensProps>({
  events,
  messages,
}: AssistedQueryFeed): NonNullable<AskSeerPollingResponse<T>['session']> {
  const event = events?.at(-1);
  if (!event) {
    return {status: 'processing'};
  }
  if (event.type === 'run_failed' && event.errorCode === 'limit_exceeded') {
    return {
      status: 'error',
      unsupported_reason: t(
        "Seer couldn't finish this search. Try narrowing your query."
      ),
    };
  }
  if (event.type !== 'run_completed') {
    return {status: 'error'};
  }

  // A retry can leave earlier structured results in the conversation.
  const result = messages
    .flatMap(message => message.content)
    .findLast(
      part =>
        part.type === 'tool_result' &&
        Array.isArray(part.structuredContent?.assisted_query_result?.responses)
    )?.structuredContent?.assisted_query_result;

  if (!result) {
    return {status: 'error'};
  }

  return {
    status: 'completed',
    // The existing search-bar transforms unpack this response envelope.
    final_response: result as unknown as T,
    final_query: result.responses[0]?.query,
    unsupported_reason: result.unsupported_reason,
  };
}
