import {useCallback, useMemo} from 'react';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {NewQuery} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {EventView} from 'sentry/utils/discover/eventView';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {formatSort} from 'sentry/views/explore/contexts/pageParamsContext/sortBys';
import {useExploreQuerySpeed} from 'sentry/views/explore/hooks/useExploreQuerySpeed';
import {
  useProgressiveQuery,
  type RPCQueryExtras,
} from 'sentry/views/explore/hooks/useProgressiveQuery';
import type {TraceMetric} from 'sentry/views/explore/metrics/metricQuery';
import {
  useMetricVisualize,
  useMetricVisualizes,
} from 'sentry/views/explore/metrics/metricsQueryParams';
import {TraceMetricKnownFieldKey} from 'sentry/views/explore/metrics/types';
import {makeMetricsAggregate} from 'sentry/views/explore/metrics/utils';
import {
  useQueryParamsAggregateSortBys,
  useQueryParamsGroupBys,
  useQueryParamsQuery,
} from 'sentry/views/explore/queryParams/context';
import {
  isVisualizeEquation,
  type Visualize,
} from 'sentry/views/explore/queryParams/visualize';
import {useSpansQuery} from 'sentry/views/insights/common/queries/useSpansQuery';

interface UseMetricAggregatesTableOptions {
  enabled: boolean;
  limit: number;
  traceMetric: TraceMetric;
  queryExtras?: RPCQueryExtras;
  staleTime?: number;
}

interface MetricAggregatesTableResult {
  eventView: EventView;
  fields: string[];
  result: ReturnType<typeof useSpansQuery<any[]>>;
}

/** Ungrouped queries always return a row, this tells an empty one apart from real data. */
function makeHasDataAggregate(traceMetric: TraceMetric): string {
  // The API only supports aggregates of the value for histograms
  if (traceMetric.type === 'histogram') {
    return makeMetricsAggregate({aggregate: 'count', traceMetric});
  }
  return makeMetricsAggregate({
    aggregate: 'count_unique',
    traceMetric,
    attribute: TraceMetricKnownFieldKey.METRIC_NAME,
  });
}

function getMetricAggregatesGroupedFields(
  groupBys: readonly string[],
  visualizes: readonly Visualize[]
): string[] {
  const allFields: string[] = [];

  for (const groupBy of groupBys) {
    if (groupBy && !allFields.includes(groupBy)) {
      allFields.push(groupBy);
    }
  }

  for (const visualize of visualizes) {
    if (visualize.yAxis && !allFields.includes(visualize.yAxis)) {
      allFields.push(visualize.yAxis);
    }
  }

  return allFields.filter(Boolean);
}

/**
 * Every field the aggregates table queries, including the trailing has-data
 * aggregate that the grouped fields alone omit.
 */
export function getMetricAggregatesFields(
  groupBys: readonly string[],
  visualizes: readonly Visualize[],
  traceMetric: TraceMetric
): string[] {
  const fields = getMetricAggregatesGroupedFields(groupBys, visualizes);
  if (visualizes.every(isVisualizeEquation)) {
    return fields;
  }
  return Array.from(new Set([...fields, makeHasDataAggregate(traceMetric)]));
}

export function useMetricAggregatesTable({
  enabled,
  limit,
  traceMetric,
  queryExtras,
  staleTime,
}: UseMetricAggregatesTableOptions) {
  const {isReady: querySpeedReady, samplingMode} = useExploreQuerySpeed();
  const visualize = useMetricVisualize();
  const canTriggerHighAccuracy = useCallback(
    (result: ReturnType<typeof useMetricAggregatesTableImp>['result']) => {
      if (isVisualizeEquation(visualize)) {
        return false;
      }
      const hasDataAggregate = makeHasDataAggregate(traceMetric);
      const canGoToHigherAccuracyTier = result.meta?.dataScanned === 'partial';
      const hasData =
        defined(result.data) &&
        (result.data.length > 1 ||
          (result.data.length === 1 && Boolean(result.data[0][hasDataAggregate])));
      return !hasData && canGoToHigherAccuracyTier;
    },
    [traceMetric, visualize]
  );
  return useProgressiveQuery<typeof useMetricAggregatesTableImp>({
    queryHookImplementation: useMetricAggregatesTableImp, // oxlint-disable-line react/hooks -- useProgressiveQuery takes the query hook as a value and calls it per accuracy tier.
    queryHookArgs: {
      enabled: enabled && querySpeedReady,
      limit,
      traceMetric,
      queryExtras,
      staleTime,
    },
    queryOptions: {canTriggerHighAccuracy, samplingMode},
  });
}

function useMetricAggregatesTableImp({
  enabled,
  limit,
  traceMetric,
  queryExtras,
  staleTime,
}: UseMetricAggregatesTableOptions): MetricAggregatesTableResult {
  const {selection} = usePageFilters();
  const visualizes = useMetricVisualizes();

  const groupBys = useQueryParamsGroupBys();
  const query = useQueryParamsQuery();
  const sortBys = useQueryParamsAggregateSortBys();

  const isEquation = visualizes.every(isVisualizeEquation);

  const fields = useMemo(
    () => getMetricAggregatesGroupedFields(groupBys, visualizes),
    [groupBys, visualizes]
  );

  const eventView = useMemo(() => {
    const discoverQuery: NewQuery = {
      id: undefined,
      name: 'Explore - Application Metric Aggregates',
      fields: getMetricAggregatesFields(groupBys, visualizes, traceMetric),
      orderby: sortBys.map(formatSort),
      query,
      version: 2,
      dataset: DiscoverDatasets.TRACEMETRICS,
    };

    return EventView.fromNewQueryWithPageFilters(discoverQuery, selection);
  }, [groupBys, visualizes, query, selection, sortBys, traceMetric]);

  const result = useSpansQuery({
    enabled:
      enabled &&
      fields.length > 0 &&
      (isEquation
        ? visualizes.every(
            visualize => isVisualizeEquation(visualize) && visualize.expression.text
          )
        : Boolean(traceMetric.name)),
    eventView,
    initialData: [],
    limit,
    referrer: 'api.explore.metric-aggregates-table',
    queryExtras,
    staleTime,
  });

  return useMemo(() => {
    return {eventView, fields, result};
  }, [eventView, fields, result]);
}
