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
  query?: string;
}

/**
 * Fetches every release in the time range, one page of 1000 at a time.
 */
export function useReleaseStats(
  {datetime, environments, projects, query}: UseReleaseStatsParams,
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
          ...(query ? {query} : {}),
        },
        staleTime,
      }
    )
  );

  const {isLoading, isPending, isError, error, data} = result;

  useFetchAllPages({result});

  return {
    isLoading,
    isPending,
    isError,
    error,
    releases: data?.pages.flatMap(page => page.json),
  };
}
