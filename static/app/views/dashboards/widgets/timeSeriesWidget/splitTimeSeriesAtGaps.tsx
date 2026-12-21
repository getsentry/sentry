import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';

/**
 * Splits a time series at its missing values, into one time series for each
 * group of consecutive values. ECharts leaves a gap in a line or an area at a
 * missing value, so it draws each of these as one connected line
 */
export function splitTimeSeriesAtGaps(timeSeries: TimeSeries): TimeSeries[] {
  const groups: Array<TimeSeries['values']> = [[]];

  for (const item of timeSeries.values) {
    if (item.value === null) {
      groups.push([]);
    } else {
      groups.at(-1)?.push(item);
    }
  }

  return groups
    .filter(values => values.length > 0)
    .map(values => ({...timeSeries, values}));
}
