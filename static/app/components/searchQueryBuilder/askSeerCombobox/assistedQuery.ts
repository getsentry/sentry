import {uuid4} from '@sentry/core';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import type {HarnessMessagesPage} from 'sentry/utils/seer/harnessV2';

import type {AskSeerSession, AskSeerStrategy, SeerRawResponse} from './types';

export const ASSISTED_QUERY_AGENT = 'assisted_query';

export type AssistedQueryFeed = HarnessMessagesPage<{
  assisted_query_result?: SeerRawResponse;
}>;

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
      path: {organizationIdOrSlug: orgSlug, agent: ASSISTED_QUERY_AGENT},
    }),
    data: {message: {content: [{type: 'text', text: query}]}, parameters},
    options: {headers: {'Idempotency-Key': uuid4()}},
  });
  return response.conversation?.id;
}

export function getAssistedQuerySession({
  events,
  messages,
}: AssistedQueryFeed): AskSeerSession<SeerRawResponse> {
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
