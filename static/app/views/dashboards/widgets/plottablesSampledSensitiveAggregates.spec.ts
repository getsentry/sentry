import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import type {TimeSeriesItem} from './common/types';
import {Line} from './timeSeriesWidget/plottables/line';
import {Thresholds} from './timeSeriesWidget/plottables/thresholds';
import {plottablesSampledSensitiveAggregates} from './plottablesSampledSensitiveAggregates';

describe('plottablesSampledSensitiveAggregates', () => {
  it('names each sampled sensitive aggregate once', () => {
    expect(
      plottablesSampledSensitiveAggregates([
        makeLine('avg(span.duration)', [{sampleRate: 0.5, confidence: 'high'}]),
        makeLine('p100(span.duration)', [{sampleRate: 0.5, confidence: 'high'}]),
        makeLine('p100(span.self_time)', [{sampleRate: 0.5, confidence: 'high'}]),
        makeLine('count_unique_if(`span.op:db`,user)', [
          {sampleRate: 0.5, confidence: 'high'},
        ]),
        makeLine('equation|max(span.duration) - min(span.duration)', [
          {sampleRate: 0.5, confidence: 'high'},
        ]),
        new Thresholds({thresholds: {max_values: {max1: 100}, unit: null}}),
      ])
    ).toEqual(['p100', 'count_unique', 'max', 'min']);
  });

  it('ignores sensitive aggregates that are not sampled', () => {
    expect(
      plottablesSampledSensitiveAggregates([
        makeLine('min(span.duration)', [{sampleRate: 1}]),
      ])
    ).toEqual([]);
  });
});

function makeLine(yAxis: string, points: Array<Partial<TimeSeriesItem>>) {
  return new Line(
    TimeSeriesFixture({
      yAxis,
      values: points.map((point, index) => ({timestamp: index, value: 1, ...point})),
    })
  );
}
