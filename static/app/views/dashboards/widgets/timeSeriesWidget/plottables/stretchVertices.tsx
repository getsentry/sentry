import type {CustomSeriesRenderItemAPI} from 'echarts';
import clamp from 'lodash/clamp';
import sortedIndexBy from 'lodash/sortedIndexBy';
import sortedLastIndexBy from 'lodash/sortedLastIndexBy';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {interpolateLinearly} from 'sentry/utils/number/interpolateLinearly';

import type {StackedPoint, Stretch} from './findLowConfidenceStretches';

/**
 * A point on both edges of a stretch, in pixels
 */
type Vertex = {bottom: number; top: number; x: number};

/**
 * The stretch's vertices in pixels, from `start` to `end`. ECharts draws
 * straight lines between data points on screen, so the ends are interpolated
 * in pixels, between the data points on either side
 */
export function stretchVertices(
  {run, start, end}: Stretch,
  api: CustomSeriesRenderItemAPI,
  {y, height}: CartesianCoordSys
): Vertex[] {
  // Where ECharts starts an area with nothing under it: zero, or the edge of
  // the plot closest to zero when the Y axis doesn't reach it
  const zeroY = api.coord([start, 0])[1];
  const originY =
    defined(zeroY) && Number.isFinite(zeroY) ? clamp(zeroY, y, y + height) : y + height;

  const toPixels = ({timestamp, top, bottom}: StackedPoint): Vertex => {
    const [x = 0, topY = 0] = api.coord([timestamp, top]);
    const bottomY = defined(bottom) ? (api.coord([timestamp, bottom])[1] ?? 0) : originY;
    return {x, top: topY, bottom: bottomY};
  };

  const vertexAt = (timestamp: number): Vertex => {
    const afterIndex = sortedIndexBy(run, {timestamp} as StackedPoint, 'timestamp');
    const after = run[afterIndex];
    const before = run[afterIndex - 1];
    if (!after || !before || after.timestamp === timestamp) {
      return toPixels(after ?? before ?? {timestamp, top: 0});
    }

    const beforeVertex = toPixels(before);
    const afterVertex = toPixels(after);
    const interpolate = (key: keyof Vertex) =>
      interpolateLinearly(
        [before.timestamp, beforeVertex[key]],
        [after.timestamp, afterVertex[key]],
        timestamp
      );

    return {x: interpolate('x'), top: interpolate('top'), bottom: interpolate('bottom')};
  };

  const pointsInside = run.slice(
    sortedLastIndexBy(run, {timestamp: start} as StackedPoint, 'timestamp'),
    sortedIndexBy(run, {timestamp: end} as StackedPoint, 'timestamp')
  );

  return [vertexAt(start), ...pointsInside.map(toPixels), vertexAt(end)];
}
