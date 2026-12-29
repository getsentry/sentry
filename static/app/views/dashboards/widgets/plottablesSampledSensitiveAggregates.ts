import {SAMPLING_SENSITIVE_AGGREGATES} from 'sentry/views/explore/utils';

import {ContinuousTimeSeries} from './timeSeriesWidget/plottables/continuousTimeSeries';
import type {Plottable} from './timeSeriesWidget/plottables/plottable';

/**
 * Names of aggregates like `max` or `count_unique` that are plotted from sampled data. Sentry can't extrapolate them or estimate their confidence, so any sampling makes them unreliable.
 */
export function plottablesSampledSensitiveAggregates(plottables: Plottable[]): string[] {
  const names = new Set<string>();

  for (const plottable of plottables) {
    if (!(plottable instanceof ContinuousTimeSeries) || plottable.confidence === 'full') {
      continue;
    }

    for (const aggregate of plottable.aggregates) {
      if (SAMPLING_SENSITIVE_AGGREGATES.has(aggregate)) {
        names.add(aggregate);
      }
    }
  }

  return [...names];
}
