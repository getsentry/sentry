import {skipToken, useInfiniteQuery, useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';

import {useFetchAllPages} from './api/apiFetch';
import {apiOptions} from './api/apiOptions';
import {intervalToMilliseconds} from './duration/intervalToMilliseconds';
import {getUtcDateString} from './dates';
import {useOrganization} from './useOrganization';

interface ReleaseMetaBasic {
  date: string;
  version: string;
}

interface UseReleaseStatsParams {
  datetime: Parameters<typeof normalizeDateTimeParams>[0];
  environments: readonly string[];
  projects: readonly number[];
}

/**
 * This is intended to fetch "all" releases, we have a default limit of
 * 10 pages (of 1000 results) to be slightly cautious.
 */
export function useReleaseStats(
  {datetime, environments, projects}: UseReleaseStatsParams,
  queryOptions?: {enabled?: boolean; staleTime?: number}
) {
  const organization = useOrganization();
  const {statsPeriod, start, end, ...dateTimeParams} = normalizeDateTimeParams(datetime);
  const staleTime = queryOptions?.staleTime ?? Infinity;

  // Resolve a relative period once and share it through the cache, so every
  // chart requests the same window and the query key stays stable.
  function resolveDateRange() {
    if (!statsPeriod) {
      return {start, end};
    }
    const rangeEnd = moment().startOf('minute').add(1, 'minute');
    const rangeStart = rangeEnd
      .clone()
      .subtract(intervalToMilliseconds(statsPeriod), 'milliseconds');
    return {start: getUtcDateString(rangeStart), end: getUtcDateString(rangeEnd)};
  }

  const {data: dateRange} = useQuery({
    queryKey: ['releaseStatsDateRange', statsPeriod, start, end] as const,
    queryFn: resolveDateRange,
    initialData: resolveDateRange,
    staleTime,
  });

  const result = useInfiniteQuery(
    apiOptions.asInfinite<ReleaseMetaBasic[]>()(
      '/organizations/$organizationIdOrSlug/releases/stats/',
      {
        path:
          queryOptions?.enabled === false
            ? skipToken
            : {organizationIdOrSlug: organization.slug},
        query: {
          environment: environments,
          project: projects,
          ...dateTimeParams,
          ...dateRange,
        },
        staleTime,
      }
    )
  );

  const {isLoading, isPending, isError, error, data} = result;
  const currentNumberPages = data?.pages.length ?? 0;

  // Auto-fetch each page, one at a time
  useFetchAllPages({result, enabled: currentNumberPages + 1 < 10});

  return {
    isLoading,
    isPending,
    isError,
    error,
    releases: data?.pages.flatMap(page => page.json),
  };
}
