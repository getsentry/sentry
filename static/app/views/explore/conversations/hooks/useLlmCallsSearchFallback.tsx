import {useEffect} from 'react';
import {useQuery} from '@tanstack/react-query';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useCombinedQuery} from 'sentry/views/insights/pages/agents/hooks/useCombinedQuery';
import {agentSpanDataOptions} from 'sentry/views/insights/pages/agents/queries/agentSpanDataOptions';
import {getAiClientSpansFilter} from 'sentry/views/insights/pages/agents/utils/query';

interface UseLlmCallsSearchFallbackOptions {
  enabled: boolean;
  onFallback: () => void;
}

/**
 * Calls `onFallback` when the search from the URL matches LLM calls that can't
 * show up as conversations because they have no conversation ID.
 */
export function useLlmCallsSearchFallback({
  enabled,
  onFallback,
}: UseLlmCallsSearchFallbackOptions) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const query = useCombinedQuery(
    `${getAiClientSpansFilter()} !has:gen_ai.conversation.id`
  );

  const {data, isPending} = useQuery({
    ...agentSpanDataOptions({
      organizationSlug: organization.slug,
      selection,
      query,
      referrer: 'api.explore.spans-samples-table',
    }),
    enabled,
    retry: false,
  });
  const shouldFallback = enabled && (data?.data.length ?? 0) > 0;

  useEffect(() => {
    if (shouldFallback) {
      onFallback();
    }
  }, [shouldFallback, onFallback]);

  return {isChecking: enabled && (isPending || shouldFallback)};
}
