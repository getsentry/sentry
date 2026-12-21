import type {CustomSeriesRenderItemAPI} from 'echarts';
import clamp from 'lodash/clamp';
import sortedIndexBy from 'lodash/sortedIndexBy';
import sortedLastIndexBy from 'lodash/sortedLastIndexBy';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {interpolateLinearly} from 'sentry/utils/number/interpolateLinearly';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import type {
  TimeSeries,
  TimeSeriesItem,
} from 'sentry/views/dashboards/widgets/common/types';

/**
 * The pixel points of a time series' line from `timeRange.start` to
 * `timeRange.end`, for a `polyline` or `polygon` in a custom series. ECharts
 * draws straight lines between data points on screen, so the ends are
 * interpolated in pixels, between the items on either side.
 *
 * `y` is where an item sits on the Y axis. `undefined` puts it where ECharts
 * starts an area with nothing under it: zero, or the edge of the plot closest
 * to zero when the Y axis doesn't reach it
 *
 * @param timeSeries A time series without missing values, sorted by timestamp,
 * such as one from `splitTimeSeriesAtGaps`
 */
export function linePoints(
  {values: items}: TimeSeries,
  {start, end}: TimeRange,
  y: (item: TimeSeriesItem) => number | undefined,
  api: CustomSeriesRenderItemAPI,
  {y: plotTop, height}: CartesianCoordSys
): number[][] {
  const zeroY = api.coord([start, 0])[1];
  const originY =
    defined(zeroY) && Number.isFinite(zeroY)
      ? clamp(zeroY, plotTop, plotTop + height)
      : plotTop + height;

  const toPixels = (item: TimeSeriesItem): [number, number] => {
    const value = y(item);
    if (!defined(value)) {
      return [api.coord([item.timestamp, 0])[0] ?? 0, originY];
    }

    const [pixelX = 0, pixelY = 0] = api.coord([item.timestamp, value]);
    return [pixelX, pixelY];
  };

  const pointAt = (timestamp: number): [number, number] => {
    const afterIndex = sortedIndexBy(items, {timestamp} as TimeSeriesItem, 'timestamp');
    const after = items[afterIndex];
    const before = items[afterIndex - 1];
    if (!after || !before || after.timestamp === timestamp) {
      return toPixels(after ?? before ?? {timestamp, value: 0});
    }

    const beforePoint = toPixels(before);
    const afterPoint = toPixels(after);
    const interpolate = (axis: 0 | 1) =>
      interpolateLinearly(
        [before.timestamp, beforePoint[axis]],
        [after.timestamp, afterPoint[axis]],
        timestamp
      );

    return [interpolate(0), interpolate(1)];
  };

  const itemsInside = items.slice(
    sortedLastIndexBy(items, {timestamp: start} as TimeSeriesItem, 'timestamp'),
    sortedIndexBy(items, {timestamp: end} as TimeSeriesItem, 'timestamp')
  );

  return [pointAt(start), ...itemsInside.map(toPixels), pointAt(end)];
}
