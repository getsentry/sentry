import type {QueryClient} from '@tanstack/react-query';

import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import {getInvestigationDetailQueryOptions} from './api';
import type {InvestigationListItem} from './types';

/** Updates the investigation in the detail cache and in every cached list page. */
export function updateInvestigationCache(
  queryClient: QueryClient,
  organizationSlug: string,
  investigationId: string,
  update: <T extends InvestigationListItem>(current: T) => T
) {
  const options = getInvestigationDetailQueryOptions(organizationSlug, investigationId);

  queryClient.setQueryData(options.queryKey, previous =>
    previous ? {...previous, json: update(previous.json)} : previous
  );
  queryClient.setQueriesData(
    apiOptions.queryFilter('/organizations/$organizationIdOrSlug/notebooks/', {
      path: {organizationIdOrSlug: organizationSlug},
    }),
    (previous: ApiResponse<InvestigationListItem[]> | undefined) =>
      previous && {
        ...previous,
        json: previous.json.map(item =>
          item.id === investigationId ? update(item) : item
        ),
      }
  );
}
