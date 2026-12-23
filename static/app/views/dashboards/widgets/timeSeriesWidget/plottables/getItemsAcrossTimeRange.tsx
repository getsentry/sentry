import type {TimeRange} from 'sentry/utils/timeSeries/dataTimeline';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

type ItemWithValue = {timestamp: number; value: number};

/**
 * The items to connect to draw a line, or the edge of an area, all the way
 * across a time range: the items in the time range, and the nearest one on each
 * side of it.
 *
 * The items on each side are needed because a bucket starts and ends halfway
 * between two items. With only the items in the time range, `B` and `C` here,
 * the drawing would stop short of both ends of it:
 *
 *              time range
 *           |<----------->|
 *       A   |  B-------C  |   D       items in the time range
 *       A------B-------C------D       with the item on each side
 *
 * The result reaches past the time range, so clip the drawing to it.
 *
 * An item on either side that has no value is left out. Charts leave a gap
 * there, so there's nothing to draw across
 */
export function getItemsAcrossTimeRange(
  items: readonly TimeSeriesItem[],
  {start, end}: TimeRange
): ItemWithValue[] {
  const before = items.findLastIndex(({timestamp}) => timestamp < start);
  const after = items.findIndex(({timestamp}) => timestamp > end);

  return items
    .slice(Math.max(before, 0), after === -1 ? undefined : after + 1)
    .flatMap(({timestamp, value}) => (value === null ? [] : [{timestamp, value}]));
}
