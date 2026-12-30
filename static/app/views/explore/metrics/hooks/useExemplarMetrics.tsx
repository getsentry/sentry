import {useMemo} from 'react';
import {useQuery} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import {EXPLORE_FIVE_MIN_STALE_TIME} from 'sentry/views/explore/constants';
import {EXEMPLAR_METRIC_TYPE} from 'sentry/views/explore/metrics/constants';
import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import {useMetricsFrozenTracePeriod} from 'sentry/views/explore/metrics/metricsFrozenContext';
import {
  TraceMetricKnownFieldKey,
  type TraceMetricEventsResponseItem,
  type TraceMetricEventsResult,
} from 'sentry/views/explore/metrics/types';

/**
 * Exemplar rows don't store the type of the metric they are a sample of. Returns the
 * metrics of all exemplars in `rows` by metric name.
 */
export function useExemplarMetrics(
  rows: TraceMetricEventsResponseItem[] | undefined
): Map<string, TraceMetric> {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const frozenTracePeriod = useMetricsFrozenTracePeriod();

  const names = new Set<string>();
  for (const row of rows ?? []) {
    if ((row[TraceMetricKnownFieldKey.METRIC_TYPE] as string) === EXEMPLAR_METRIC_TYPE) {
      names.add(row[TraceMetricKnownFieldKey.METRIC_NAME]);
    }
  }

  const search = new MutableSearch('');
  search.addFilterValue(`!${TraceMetricKnownFieldKey.METRIC_TYPE}`, EXEMPLAR_METRIC_TYPE);
  search.addFilterValueList(TraceMetricKnownFieldKey.METRIC_NAME, [...names].sort());

  const {data} = useQuery({
    ...apiOptions.as<TraceMetricEventsResult>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...normalizeDateTimeParams(frozenTracePeriod ?? selection.datetime),
          dataset: DiscoverDatasets.TRACEMETRICS,
          field: [
            TraceMetricKnownFieldKey.METRIC_NAME,
            TraceMetricKnownFieldKey.METRIC_TYPE,
            TraceMetricKnownFieldKey.METRIC_UNIT,
            `count(${TraceMetricKnownFieldKey.METRIC_NAME})`,
          ],
          query: search.formatString(),
          project: selection.projects.map(String),
          environment: selection.environments,
          referrer: 'api.explore.metric-options',
        },
        staleTime: EXPLORE_FIVE_MIN_STALE_TIME,
      }
    ),
    enabled: names.size > 0,
  });

  return useMemo(
    () =>
      new Map(
        data?.data.map(row => [
          row[TraceMetricKnownFieldKey.METRIC_NAME],
          {
            name: row[TraceMetricKnownFieldKey.METRIC_NAME],
            type: row[TraceMetricKnownFieldKey.METRIC_TYPE],
            unit: row[TraceMetricKnownFieldKey.METRIC_UNIT] || undefined,
          },
        ])
      ),
    [data]
  );
}
