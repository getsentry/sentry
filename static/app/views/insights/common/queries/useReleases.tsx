import {queryOptions, useQueries, useQuery} from '@tanstack/react-query';
import chunk from 'lodash/chunk';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {ReleasesSortOption} from 'sentry/constants/releases';
import type {NewQuery} from 'sentry/types/organization';
import type {Release} from 'sentry/types/release';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {TableData} from 'sentry/utils/discover/discoverQuery';
import {EventView} from 'sentry/utils/discover/eventView';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {decodeScalar} from 'sentry/utils/queryString';
import {escapeFilterValue} from 'sentry/utils/tokenizeSearch';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';

function useReleases() {
  const organization = useOrganization();
  const location = useLocation();
  const {selection, isReady} = usePageFilters();
  const {environments, projects} = selection;

  const releaseResults = useQuery({
    ...apiOptions.as<Release[]>()('/organizations/$organizationIdOrSlug/releases/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        project: projects,
        per_page: 50,
        environment: environments,
        sort: ReleasesSortOption.DATE,
        flatten: 0,
      },
      staleTime: Infinity,
    }),
    enabled: isReady,
    retry: false,
  });

  const chunks = releaseResults.data?.length ? chunk(releaseResults.data, 10) : [];

  const releaseMetrics = useQueries({
    queries: chunks.map(releases => {
      const newQuery: NewQuery = {
        name: '',
        fields: ['release', 'count()'],
        query: `transaction.op:[ui.load,navigation] ${escapeFilterValue(
          `release:[${releases.map(r => `"${r.version}"`).join()}]`
        )}`,
        dataset: DiscoverDatasets.SPANS,
        version: 2,
        projects: selection.projects,
      };
      const eventView = EventView.fromNewQueryWithPageFilters(newQuery, selection);
      return queryOptions({
        ...apiOptions.as<TableData>()('/organizations/$organizationIdOrSlug/events/', {
          path: {organizationIdOrSlug: organization.slug},
          query: {
            ...eventView.getEventsAPIPayload(location),
            referrer: 'api.insights.mobile-release-selector',
          },
          staleTime: Infinity,
        }),
        enabled: isReady && !releaseResults.isPending,
        retry: false,
      });
    }),
  });

  const metricsFetched = releaseMetrics.every(result => result.isFetched);

  return {isLoading: !metricsFetched || releaseResults.isPending};
}

export function useReleaseSelection(): {
  isLoading: boolean;
  primaryRelease: string | undefined;
} {
  const location = useLocation();

  const {isLoading} = useReleases();

  const primaryReleaseFromQuery = decodeScalar(location.query.primaryRelease);

  const primaryRelease =
    primaryReleaseFromQuery === '' ? undefined : primaryReleaseFromQuery;

  return {primaryRelease, isLoading};
}
