import type {CustomSeriesRenderItemAPI} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';
import type {
  TimeSeries,
  TimeSeriesItem,
} from 'sentry/views/dashboards/widgets/common/types';

import {linePoints} from './linePoints';
import type {YAxisOffsets} from './yAxisOffsets';

/**
 * The shape of a `polygon` that covers a stacked area's band, from
 * `timeRange.start` to `timeRange.end`. It runs along the top of the band, the
 * area's values on top of the areas under it, then back along the bottom, the
 * top of the areas under it (see `YAxisOffsets`)
 *
 * @param timeSeries A time series without missing values, sorted by timestamp,
 * such as one from `splitTimeSeriesAtGaps`
 */
export function bandShape(
  timeSeries: TimeSeries,
  timeRange: TimeRange,
  yAxisOffsets: YAxisOffsets,
  api: CustomSeriesRenderItemAPI,
  coordSys: CartesianCoordSys
): {points: number[][]} {
  const place = ({timestamp, value}: TimeSeriesItem) =>
    defined(value) ? yAxisOffsets.place(timestamp, value) : undefined;

  const top = linePoints(timeSeries, timeRange, item => place(item)?.top, api, coordSys);
  const bottom = linePoints(
    timeSeries,
    timeRange,
    item => place(item)?.bottom,
    api,
    coordSys
  );

  return {points: [...top, ...bottom.reverse()]};
}
