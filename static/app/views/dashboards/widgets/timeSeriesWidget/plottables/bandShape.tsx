import type {CustomSeriesRenderItemAPI} from 'echarts';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import type {TimeRangeWithData} from 'sentry/utils/timeSeries/dataTimeline';
import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

import {linePoints} from './linePoints';
import type {LineItem} from './lineTimeline';
import type {YAxisOffsets} from './yAxisOffsets';

/**
 * The shape of a `polygon` that covers a stacked area's band over a time range
 * from `lineTimeline`. It runs along the top of the band, the area's values on
 * top of the areas under it, then back along the bottom, the top of the areas
 * under it (see `YAxisOffsets`)
 */
export function bandShape(
  timeRange: TimeRangeWithData<LineItem>,
  yAxisOffsets: YAxisOffsets,
  api: CustomSeriesRenderItemAPI,
  coordSys: CartesianCoordSys
): {points: number[][]} {
  const place = ({timestamp, value}: TimeSeriesItem) =>
    defined(value) ? yAxisOffsets.place(timestamp, value) : undefined;

  const top = linePoints(timeRange, item => place(item)?.top, api, coordSys);
  const bottom = linePoints(timeRange, item => place(item)?.bottom, api, coordSys);

  return {points: [...top, ...bottom.reverse()]};
}
