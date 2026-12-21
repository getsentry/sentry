import type {QueryClient, QueryFilters} from '@tanstack/react-query';

import type {Integration} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {safeParseQueryKey} from 'sentry/utils/api/apiQueryKey';

// The list filters this helper can check. A list with any other filter, such as
// `features`, may leave the integration out, so it is only refetched.
const CHECKABLE_FILTERS = new Set([
  'includeConfig',
  'integrationType',
  'providerKey',
  'provider_key',
]);

interface AddInstalledIntegrationOptions {
  integration: Integration;
  /**
   * The `integrationType` list the integration belongs in, such as `messaging`.
   */
  integrationType: string;
  organization: Organization;
  queryClient: QueryClient;
}

/**
 * Adds a just-installed integration to the org's cached integration lists that
 * should hold it, so they show it at once, then refetches them in the background.
 */
export function addInstalledIntegration({
  integration,
  integrationType,
  organization,
  queryClient,
}: AddInstalledIntegrationOptions) {
  const orgLists = apiOptions.queryFilter(
    '/organizations/$organizationIdOrSlug/integrations/',
    {path: {organizationIdOrSlug: organization.slug}}
  );
  const queryOf = (queryKey: readonly unknown[]) =>
    safeParseQueryKey(queryKey)?.options.query ?? {};
  const mayHoldIntegration = (query: Record<string, unknown>) => {
    const providerKey = query.providerKey ?? query.provider_key;
    return (
      (!providerKey || providerKey === integration.provider.key) &&
      (!query.integrationType || query.integrationType === integrationType)
    );
  };

  const listsToUpdate: QueryFilters = {
    ...orgLists,
    predicate: ({queryKey}) => {
      const query = queryOf(queryKey);
      return (
        mayHoldIntegration(query) &&
        Object.keys(query).every(filter => CHECKABLE_FILTERS.has(filter))
      );
    },
  };
  queryClient.setQueriesData(
    listsToUpdate,
    (previous: ApiResponse<Integration[]> | undefined) =>
      // Paged lists keep their data in pages; leave those to the refetch.
      previous && Array.isArray(previous.json)
        ? {
            ...previous,
            // A reinstall keeps the integration's id, so replace its old entry.
            json: [
              ...previous.json.filter(item => item.id !== integration.id),
              integration,
            ],
          }
        : previous
  );

  void queryClient.invalidateQueries({
    ...orgLists,
    predicate: ({queryKey}) => mayHoldIntegration(queryOf(queryKey)),
  });
}
