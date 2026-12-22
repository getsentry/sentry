import {Timeline} from 'sentry/utils/timeSeries/timeline';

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

  const complete = Timeline.union(
    timeSeries.map(plottable => plottable.completeTimeline)
  );
  const lowConfidence = Timeline.union(
    timeSeries.map(plottable => plottable.lowConfidenceTimeline)
  );

  return lowConfidence.shareOf(complete) > threshold;
}
