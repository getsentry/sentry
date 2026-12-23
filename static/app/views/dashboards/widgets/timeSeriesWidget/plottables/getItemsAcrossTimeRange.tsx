import type {TimeRange} from 'sentry/utils/timeSeries/dataTimeline';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

type ItemWithValue = {timestamp: number; value: number};

/**
 * The items needed to draw a line, or the edge of an area, over whole buckets:
 * the items in the time range, and the nearest one on each side of it.
 *
 * Low confidence marks cover whole buckets, but a chart draws a line between
 * items, and a bucket has only one item, in its middle. For example, say only
 * the 02:00 bucket has low confidence. It runs from 01:30 to 02:30:
 *
 *              01:30           02:30
 *                |    bucket     |
 *     01:00 -----|---- 02:00 ----|----- 03:00
 *
 * The line inside the bucket is half of the line from 01:00 to 02:00, and half
 * of the line from 02:00 to 03:00. Drawing those two lines takes all three
 * items. The 02:00 item on its own is a single point, so nothing would show.
 *
 * The lines reach past the bucket, so clip the drawing to the time range.
 *
 * An item on either side that has no value is left out. The chart has a gap
 * there, so there's no line to draw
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
