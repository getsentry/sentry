import {
  aggregateOutputType,
  type AggregationOutputType,
} from 'sentry/utils/discover/fields';
import {derivedMetricsToField} from 'sentry/views/dashboards/datasetConfig/utils/releaseQueryFields';
import {
  DERIVED_STATUS_METRICS_PATTERN,
  SESSIONS_TAGS,
} from 'sentry/views/dashboards/widgetBuilder/releaseWidget/fields';

export function changeObjectValuesToTypes(
  obj: Record<string, number | string | null> | undefined
) {
  return Object.keys(obj ?? {}).reduce<Record<string, AggregationOutputType>>(
    (acc, key) => {
      acc[key] = SESSIONS_TAGS.includes(key) ? 'string' : aggregateOutputType(key);
      return acc;
    },
    {}
  );
}

export function mapDerivedMetricsToFields<T extends string | number | null>(
  results: Record<string, T>
) {
  const mappedResults: Record<string, T> = {};
  for (const [key, value] of Object.entries(results)) {
    mappedResults[derivedMetricsToField(key)] = value;
  }
  return mappedResults;
}

export function getDerivedMetrics(
  groupBy: any,
  totals: any,
  requestedStatusMetrics: any
) {
  const derivedTotals: Record<string, number | null> = {};
  if (!requestedStatusMetrics.length) {
    return derivedTotals;
  }
  if (groupBy['session.status'] === undefined) {
    return derivedTotals;
  }
  requestedStatusMetrics.forEach((status: any) => {
    const result = status.match(DERIVED_STATUS_METRICS_PATTERN);
    if (result) {
      if (groupBy['session.status'] === result[1]) {
        if (result[2] === 'session') {
          derivedTotals[status] = totals['sum(session)'];
        } else if (result[2] === 'user') {
          derivedTotals[status] = totals['count_unique(user)'];
        }
      } else {
        derivedTotals[status] = 0;
      }
    }
  });
  return derivedTotals;
}
