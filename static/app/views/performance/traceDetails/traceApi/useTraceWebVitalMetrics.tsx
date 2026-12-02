import {skipToken, useQuery} from '@tanstack/react-query';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TraceMetricKnownFieldKey} from 'sentry/views/explore/metrics/types';
import {webVitalMetricName} from 'sentry/views/explore/metrics/virtualMetricNames';
import {ORDER, type WebVitals} from 'sentry/views/insights/browser/webVitals/types';
import {getDateTimeQuery} from 'sentry/views/performance/traceDetails/useTraceOverviewData';
import type {TraceViewQueryParams} from 'sentry/views/performance/traceDetails/useTraceQueryParams';

export type WebVitalMetricRow = Record<string, string | number | null> & {
  [TraceMetricKnownFieldKey.METRIC_NAME]: string;
  [TraceMetricKnownFieldKey.METRIC_VALUE]: number;
  [TraceMetricKnownFieldKey.SPAN_ID]: string | null;
  [TraceMetricKnownFieldKey.OLD_SPAN_ID]?: string | null;
};

/**
 * The score ratio (0 to 1) each web vital metric carries as an attribute.
 */
export function webVitalScoreRatioField(vital: WebVitals) {
  return `tags[score.ratio.${vital},number]`;
}

const NO_ROWS: WebVitalMetricRow[] = [];

const FIELDS = [
  TraceMetricKnownFieldKey.SPAN_ID,
  TraceMetricKnownFieldKey.OLD_SPAN_ID,
  TraceMetricKnownFieldKey.METRIC_NAME,
  TraceMetricKnownFieldKey.METRIC_VALUE,
  ...ORDER.map(webVitalScoreRatioField),
];

/**
 * The web vital metrics of a trace, one row per vital measured on a pageload.
 */
export function useTraceWebVitalMetrics({
  enabled,
  queryParams,
  traceSlug,
}: {
  enabled: boolean;
  queryParams: TraceViewQueryParams;
  traceSlug: string;
}) {
  const organization = useOrganization();
  const search = new MutableSearch('');
  search.addFilterValue(TraceMetricKnownFieldKey.TRACE, traceSlug);
  search.addFilterValueList(
    TraceMetricKnownFieldKey.METRIC_NAME,
    ORDER.map(webVitalMetricName)
  );

  const result = useQuery(
    apiOptions.as<{data: WebVitalMetricRow[]}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path: enabled ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {
          dataset: DiscoverDatasets.TRACEMETRICS,
          field: FIELDS,
          query: search.formatString(),
          per_page: 100,
          referrer: 'api.trace-details.web-vital-metrics',
          project: [String(ALL_ACCESS_PROJECTS)],
          ...getDateTimeQuery(queryParams),
        },
        // A refetch would rebuild the tree and drop its expansion state.
        staleTime: Infinity,
      }
    )
  );

  return {
    data: enabled ? (result.data?.data ?? NO_ROWS) : undefined,
    isPending: enabled && result.isPending,
  };
}
