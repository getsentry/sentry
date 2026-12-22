import type {CustomSeriesRenderItemAPI} from 'echarts';
import clamp from 'lodash/clamp';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {interpolateLinearly} from 'sentry/utils/number/interpolateLinearly';
import type {TimeRangeWithData} from 'sentry/utils/timeSeries/dataTimeline';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

import type {LineItem} from './continuousTimeSeries';

/**
 * Converts one time range of a line to the pixel coordinates of that part of
 * the line, as the `[x, y]` points of an ECharts `polyline` or `polygon`.
 *
 * ECharts draws the line itself, but it can't mark only part of it. A mark, such
 * as stripes over low confidence data, is a custom series, which has to work
 * out where the line is. That's simple at the data points, but a time range
 * usually starts and ends between two of them. For example, with these values:
 *
 *     01:00   10
 *     02:00   20
 *     03:00   40
 *
 * the time range from 01:30 to 02:30 converts to the coordinates of 15 at 01:30,
 * 20 at 02:00, and 30 at 02:30. The first and last are interpolated between
 * pixels rather than values, because that's how ECharts connects data points
 *
 * @param timeRange A time range from `lowConfidenceLineTimeline`
 * @param getValue The Y axis value to draw an item at, such as its own value, or
 * the total under it in a stack. Return `undefined` for the bottom edge of an
 * area that has nothing under it. It converts to the zero line, where ECharts
 * starts such an area, or to the edge of the plot nearest to zero if the Y axis
 * doesn't include zero
 */
export function timeRangeToCoordinates(
  {start, end, data}: TimeRangeWithData<LineItem>,
  getValue: (item: TimeSeriesItem) => number | undefined,
  api: CustomSeriesRenderItemAPI,
  {y: plotTop, height}: CartesianCoordSys
): number[][] {
  const zeroY = api.coord([start, 0])[1];
  const baselineY =
    defined(zeroY) && Number.isFinite(zeroY)
      ? clamp(zeroY, plotTop, plotTop + height)
      : plotTop + height;

  const toPixels = (item: TimeSeriesItem): [number, number] => {
    const value = getValue(item);
    if (!defined(value)) {
      return [api.coord([item.timestamp, 0])[0] ?? 0, baselineY];
    }

    const [pixelX = 0, pixelY = 0] = api.coord([item.timestamp, value]);
    return [pixelX, pixelY];
  };

  const pointBetween = (
    before: TimeSeriesItem,
    after: TimeSeriesItem,
    timestamp: number
  ): [number, number] => {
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

  const first = data.at(0);
  const last = data.at(-1);

  return [
    ...(first?.previous ? [pointBetween(first.previous, first.item, start)] : []),
    ...data.map(({item}) => toPixels(item)),
    ...(last?.next ? [pointBetween(last.item, last.next, end)] : []),
  ];
}
