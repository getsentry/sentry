import type {CustomSeriesRenderItemAPI} from 'echarts';
import clamp from 'lodash/clamp';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {interpolateLinearly} from 'sentry/utils/number/interpolateLinearly';
import type {TimeRangeWithData} from 'sentry/utils/timeSeries/dataTimeline';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

import type {LineItem} from './lineTimeline';

/**
 * The pixel points of a line over a time range from `lineTimeline`. ECharts
 * draws straight lines between data points on screen, so the ends are
 * interpolated in pixels, between the items on either side.
 *
 * `y` is where an item sits on the Y axis. `undefined` puts it where ECharts
 * starts an area with nothing under it: zero, or the edge of the plot closest
 * to zero when the Y axis doesn't reach it
 */
export function linePoints(
  {start, end, data}: TimeRangeWithData<LineItem>,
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
