import type {QueryClient} from '@tanstack/react-query';

import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import type {InvestigationDetail, InvestigationListItem} from './types';

/** Updates the investigation in the detail cache and in every cached list page. */
export function updateInvestigationCache(
  queryClient: QueryClient,
  organizationSlug: string,
  investigationId: string,
  update: <T extends InvestigationListItem>(current: T) => T
) {
  queryClient.setQueriesData(
    apiOptions.queryFilter(
      '/organizations/$organizationIdOrSlug/notebooks/$notebookId/',
      {path: {organizationIdOrSlug: organizationSlug, notebookId: investigationId}}
    ),
    (previous: ApiResponse<InvestigationDetail> | undefined) =>
      previous && {...previous, json: update(previous.json)}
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
