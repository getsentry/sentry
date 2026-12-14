import {uuid4} from '@sentry/core';
import {queryOptions} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {isRateLimitError} from 'sentry/utils/requestError/requestError';
import {
  harnessMessagesApiOptions,
  type HarnessMessagesPage,
} from 'sentry/utils/seer/harnessV2';

import type {AskSeerSession, AskSeerStrategy, SeerRawResponse} from './types';

const AGENT = 'assisted_query';
const POLL_INTERVAL = 1000; // The proxy allows 100 GETs per user per minute.
const RATE_LIMIT_RETRIES = 4;
const RATE_LIMIT_RETRY_DELAY = 5000;

type AssistedQueryResult = {assisted_query_result?: SeerRawResponse};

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

export function assistedQueryApiOptions(orgSlug: string, conversationId?: string) {
  return queryOptions({
    ...harnessMessagesApiOptions<AssistedQueryResult>(orgSlug, AGENT, conversationId),
    select: ({json}) => getSession(json),
    retry: (failureCount, error) =>
      failureCount < RATE_LIMIT_RETRIES && isRateLimitError(error),
    // Back off through the proxy's one-minute quota window before surfacing an error.
    retryDelay: failureCount => RATE_LIMIT_RETRY_DELAY * 2 ** failureCount,
    refetchInterval: ({state}) =>
      state.status === 'error' || state.data?.json.events?.length ? false : POLL_INTERVAL,
  });
}

function getSession({
  events,
  messages,
}: HarnessMessagesPage<AssistedQueryResult>): AskSeerSession {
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
    .map(part =>
      part.type === 'tool_result' ? part.structuredContent?.assisted_query_result : null
    )
    .findLast(candidate => Array.isArray(candidate?.responses));

  if (!result) {
    return {status: 'error'};
  }

  return {
    status: 'completed',
    final_response: result,
    final_query: result.responses[0]?.query,
    unsupported_reason: result.unsupported_reason,
  };
}
