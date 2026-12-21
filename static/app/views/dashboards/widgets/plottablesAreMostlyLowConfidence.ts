import {mergeTimeRanges, type TimeRange} from 'sentry/utils/timeSeries/mergeTimeRanges';

import {ContinuousTimeSeries} from './timeSeriesWidget/plottables/continuousTimeSeries';
import type {Plottable} from './timeSeriesWidget/plottables/plottable';

/**
 * Whether low confidence buckets of any plottable cover more than `threshold`
 * (a share between 0 and 1) of the time the plottables' complete buckets span,
 * empty buckets included.
 */
export function plottablesAreMostlyLowConfidence(
  plottables: Plottable[],
  threshold: number
): boolean {
  const timeSeries = plottables.filter(
    plottable => plottable instanceof ContinuousTimeSeries
  );

  const total = sumDurations(
    timeSeries.flatMap(plottable => plottable.completeTimeRanges)
  );
  if (total === 0) {
    return false;
  }

  const lowConfidence = sumDurations(
    timeSeries.flatMap(plottable => plottable.lowConfidenceTimeRanges)
  );

  return lowConfidence / total > threshold;
}

function sumDurations(timeRanges: TimeRange[]): number {
  return mergeTimeRanges(timeRanges).reduce(
    (total, timeRange) => total + (timeRange.end - timeRange.start),
    0
  );
}
