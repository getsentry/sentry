import sortedLastIndexBy from 'lodash/sortedLastIndexBy';

import {defined} from 'sentry/utils/defined';
import type {TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

import type {YAxisOffsets} from './yAxisOffsets';

/**
 * A data point, with where it sits in the stack. Without a `bottom`, it sits
 * on the Y axis value closest to zero
 */
export type StackedPoint = {timestamp: number; top: number; bottom?: number};

/**
 * A low confidence stretch, clipped to one run of consecutive data points
 */
export type Stretch = {end: number; run: StackedPoint[]; start: number};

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
