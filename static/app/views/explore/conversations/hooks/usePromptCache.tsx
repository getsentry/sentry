import {useQuery} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useCombinedQuery} from 'sentry/views/insights/pages/agents/hooks/useCombinedQuery';

interface PromptCacheConversation {
  conversationId: string;
  projectId: string | null;
  wastedUsd: number;
}

export interface PromptCacheRow {
  agent: string | null;
  callSite: {filePath: string | null; function: string | null} | null;
  calls: number;
  conversations: number;
  expiredRewrites: number;
  extendedTtlSavingsUsd: number;
  model: string;
  monthlyExtendedTtlSavingsUsd: number;
  monthlyWarmingSavingsUsd: number;
  monthlyWastedUsd: number;
  prefixChanges: number;
  provider: string | null;
  topConversations: PromptCacheConversation[];
  ttlSeconds: number | null;
  warmingCostUsd: number;
  warmingSavingsUsd: number;
  wastedUsd: number;
}

interface PromptCacheResponse {
  data: PromptCacheRow[];
  meta: {
    sampledCalls: number;
    sampledConversations: number;
    truncated: boolean;
    unpricedCalls: number;
    unsupportedCalls: number;
  };
}

export function usePromptCache() {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const query = useCombinedQuery();

  return useQuery(
    apiOptions.as<PromptCacheResponse>()(
      '/organizations/$organizationIdOrSlug/agents/prompt-cache/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          query,
          project: selection.projects,
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
        },
        staleTime: 5 * 60_000,
      }
    )
  );
}
