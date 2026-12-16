import {useMemo} from 'react';
import {useQueries, type UseQueryResult} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TraceMetricKnownFieldKey} from 'sentry/views/explore/metrics/types';

const COUNT_FIELD = `count(${TraceMetricKnownFieldKey.METRIC_NAME})`;

interface TopMetricProjectResult {
  data: Array<{[TraceMetricKnownFieldKey.PROJECT_ID]: number}>;
}

function combineTopProjectIds(results: Array<UseQueryResult<TopMetricProjectResult>>) {
  return results.map(
    result => result.data?.data[0]?.[TraceMetricKnownFieldKey.PROJECT_ID]
  );
}

interface UseTopMetricProjectIdsOptions {
  enabled: boolean;
  filters: string[];
}

export function useTopMetricProjectIds({
  enabled,
  filters,
}: UseTopMetricProjectIdsOptions): Array<number | undefined> {
  const organization = useOrganization();
  const {selection} = usePageFilters();

  const uniqueFilters = useMemo(
    () => [...new Set(filters.filter(filter => filter !== ''))],
    [filters]
  );

  const uniqueProjectIds = useQueries({
    queries: uniqueFilters.map(filter => ({
      ...apiOptions.as<TopMetricProjectResult>()(
        '/organizations/$organizationIdOrSlug/events/',
        {
          path: {organizationIdOrSlug: organization.slug},
          query: {
            dataset: DiscoverDatasets.TRACEMETRICS,
            field: [TraceMetricKnownFieldKey.PROJECT_ID, COUNT_FIELD],
            sort: `-${COUNT_FIELD}`,
            per_page: 1,
            query: filter,
            referrer: 'api.explore.metrics.top-project',
            project: selection.projects.map(String),
            environment: selection.environments,
            ...normalizeDateTimeParams(selection.datetime),
          },
          staleTime: 5 * 60 * 1000,
        }
      ),
      enabled,
    })),
    combine: combineTopProjectIds,
  });

  return useMemo(
    () => filters.map(filter => uniqueProjectIds[uniqueFilters.indexOf(filter)]),
    [filters, uniqueFilters, uniqueProjectIds]
  );
}
