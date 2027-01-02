import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import type {TimeSeriesItem} from './common/types';
import {Line} from './timeSeriesWidget/plottables/line';
import {Thresholds} from './timeSeriesWidget/plottables/thresholds';
import {plottablesAreMostlyLowConfidence} from './plottablesAreMostlyLowConfidence';

const interval = 1_000;
const threshold = 0.6;

function makeLine(items: Array<Partial<TimeSeriesItem>>) {
  return new Line(
    TimeSeriesFixture({
      meta: {valueType: 'number', valueUnit: null, interval},
      values: items.map((item, index) => ({
        timestamp: index * interval,
        value: 1,
        sampleRate: 0.5,
        confidence: 'high',
        ...item,
      })),
    })
  );
}

describe('plottablesAreMostlyLowConfidence', () => {
  it('is false without time series data', () => {
    expect(plottablesAreMostlyLowConfidence([], threshold)).toBe(false);
    expect(
      plottablesAreMostlyLowConfidence(
        [new Thresholds({thresholds: {max_values: {max1: 100}, unit: null}})],
        threshold
      )
    ).toBe(false);
  });

  it('is true only when low confidence covers more than the threshold', () => {
    const halfLow = makeLine([{confidence: 'low'}, {confidence: 'low'}, {}, {}]);
    const mostlyLow = makeLine([
      {confidence: 'low'},
      {confidence: 'low'},
      {confidence: 'low'},
      {},
    ]);

    expect(plottablesAreMostlyLowConfidence([halfLow], threshold)).toBe(false);
    expect(plottablesAreMostlyLowConfidence([mostlyLow], threshold)).toBe(true);
  });

  it('counts the first and last buckets as much as the others', () => {
    // 3 of 5 buckets is exactly the threshold, not over it
    const low = {confidence: 'low'} as const;

    expect(
      plottablesAreMostlyLowConfidence([makeLine([{}, low, low, low, {}])], 0.6)
    ).toBe(false);
  });

  it('counts low confidence from any series', () => {
    const firstHalfLow = makeLine([{confidence: 'low'}, {confidence: 'low'}, {}, {}]);
    const secondHalfLow = makeLine([{}, {}, {confidence: 'low'}, {confidence: 'low'}]);

    expect(plottablesAreMostlyLowConfidence([firstHalfLow], threshold)).toBe(false);
    expect(
      plottablesAreMostlyLowConfidence([firstHalfLow, secondHalfLow], threshold)
    ).toBe(true);
  });

  it('counts empty buckets toward the time range', () => {
    const sparse = makeLine([
      {confidence: 'low'},
      ...Array.from({length: 99}, () => ({value: null})),
    ]);

    expect(plottablesAreMostlyLowConfidence([sparse], threshold)).toBe(false);
  });

  it('ignores incomplete buckets', () => {
    expect(
      plottablesAreMostlyLowConfidence(
        [
          makeLine([
            {confidence: 'low'},
            {confidence: 'low'},
            {confidence: 'low'},
            {incomplete: true},
          ]),
        ],
        threshold
      )
    ).toBe(true);
  });
});
