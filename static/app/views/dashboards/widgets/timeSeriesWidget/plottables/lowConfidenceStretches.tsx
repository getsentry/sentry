import type {CustomSeriesRenderItemAPI} from 'echarts';
import clamp from 'lodash/clamp';
import sortedIndexBy from 'lodash/sortedIndexBy';
import sortedLastIndexBy from 'lodash/sortedLastIndexBy';

import type {CartesianCoordSys} from 'sentry/components/charts/bands/bandShapes';
import {defined} from 'sentry/utils/defined';
import {interpolateLinearly} from 'sentry/utils/number/interpolateLinearly';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

import type {YAxisOffsets} from './yAxisOffsets';

/**
 * A data point, with where it sits in the stack. Without a `bottom`, it sits
 * on the Y axis value closest to zero
 */
type StackedPoint = {timestamp: number; top: number; bottom?: number};

/**
 * A low confidence stretch, clipped to one run of consecutive data points
 */
type Stretch = {end: number; run: StackedPoint[]; start: number};

/**
 * A point on both edges of a stretch, in pixels
 */
type Vertex = {bottom: number; top: number; x: number};

/**
 * Finds the low confidence stretches of a series' line. A stretch spans half a
 * bucket either side of its low confidence data points, so its ends usually
 * fall between two data points. The line's points are placed in the stack (see
 * `YAxisOffsets`), so the stretches follow a stacked area's edges
 */
export function findLowConfidenceStretches(
  items: ReadonlyArray<{timestamp: number; value: number | null}>,
  ranges: readonly TimeRange[],
  yAxisOffsets: YAxisOffsets
): Stretch[] {
  return findStretches(splitAtGaps(items, yAxisOffsets), ranges);
}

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

/**
 * Splits the series into runs of consecutive data points, and places each
 * point in the stack. ECharts leaves a gap in a line or area at a missing
 * value, so a stretch can't cross one
 */
function splitAtGaps(
  items: ReadonlyArray<{timestamp: number; value: number | null}>,
  yAxisOffsets: YAxisOffsets
): StackedPoint[][] {
  const runs: StackedPoint[][] = [[]];

  for (const {timestamp, value} of items) {
    if (value === null) {
      runs.push([]);
    } else {
      runs.at(-1)?.push({timestamp, ...yAxisOffsets.place(timestamp, value)});
    }
  }

  return runs;
}

/**
 * Clips the low confidence ranges to each run of data points. A lone data
 * point between two gaps gets no stretch, since ECharts draws no line or area
 * for it. `ranges` are sorted and don't overlap, so each run only looks at the
 * ranges that reach it
 */
function findStretches(runs: StackedPoint[][], ranges: readonly TimeRange[]): Stretch[] {
  return runs.flatMap(run => {
    const first = run.at(0)?.timestamp;
    const last = run.at(-1)?.timestamp;
    if (!defined(first) || !defined(last) || first === last) {
      return [];
    }

    const stretches: Stretch[] = [];
    const firstRangeIndex = sortedLastIndexBy(ranges, {start: first, end: first}, 'end');
    for (const range of ranges.slice(firstRangeIndex)) {
      if (range.start >= last) {
        break;
      }

      stretches.push({
        run,
        start: Math.max(range.start, first),
        end: Math.min(range.end, last),
      });
    }

    return stretches;
  });
}

/**
 * ECharts draws line series, areas included, at this `z`. Low confidence marks
 * share it, so their `z2` can place them among the line series' own shapes
 */
export const LINE_SERIES_Z = 3;
