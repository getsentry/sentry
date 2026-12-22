import {DataTimeline} from 'sentry/utils/timeSeries/dataTimeline';
import type {
  TimeSeries,
  TimeSeriesItem,
} from 'sentry/views/dashboards/widgets/common/types';

/**
 * An item on a line, with the items that the line connects it to
 */
export type LineItem = {
  item: TimeSeriesItem;
  next?: TimeSeriesItem;
  previous?: TimeSeriesItem;
};

/**
 * The time that the line through a time series spends on the items that pass
 * `isIncluded`. An item's share of the line runs from halfway to the previous
 * item to halfway to the next, and at most half an interval either side.
 *
 * This differs from `DataTimeline.fromTimeSeries` next to a missing value. ECharts
 * breaks the line there, so the time range stops at the item instead of
 * covering its whole bucket. An item between two missing values draws no line,
 * so it covers no time
 */
export function lineTimeline(
  timeSeries: TimeSeries,
  isIncluded: (item: TimeSeriesItem) => boolean
): DataTimeline<LineItem> {
  const {
    meta: {interval},
    values,
  } = timeSeries;

  return new DataTimeline(
    values.flatMap((item, index) => {
      const previous = withValue(values[index - 1]);
      const next = withValue(values[index + 1]);
      if (!isIncluded(item) || (!previous && !next)) {
        return [];
      }

      const {timestamp} = item;
      return [
        {
          start: previous
            ? Math.max(timestamp - interval / 2, (previous.timestamp + timestamp) / 2)
            : timestamp,
          end: next
            ? Math.min(timestamp + interval / 2, (timestamp + next.timestamp) / 2)
            : timestamp,
          data: [{item, previous, next}],
        },
      ];
    })
  );
}

function withValue(item: TimeSeriesItem | undefined): TimeSeriesItem | undefined {
  return item?.value === null ? undefined : item;
}
