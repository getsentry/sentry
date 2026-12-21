import {TimeRanges} from 'sentry/utils/timeSeries/timeRanges';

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

  const total = TimeRanges.union(
    timeSeries.map(plottable => plottable.completeTimeRanges)
  ).duration;
  if (total === 0) {
    return false;
  }

  const lowConfidence = TimeRanges.union(
    timeSeries.map(plottable => plottable.lowConfidenceTimeRanges)
  ).duration;

  return lowConfidence / total > threshold;
}
