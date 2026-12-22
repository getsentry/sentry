import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import type {TimeSeriesItem} from 'sentry/views/dashboards/widgets/common/types';

import {lineTimeline} from './lineTimeline';

describe('lineTimeline', () => {
  function low(timestamp: number): TimeSeriesItem {
    return {timestamp, value: 1, confidence: 'low'};
  }

  function high(timestamp: number): TimeSeriesItem {
    return {timestamp, value: 1};
  }

  function missing(timestamp: number): TimeSeriesItem {
    return {timestamp, value: null};
  }

  function lowTimeRanges(values: TimeSeriesItem[]) {
    const meta = {...TimeSeriesFixture().meta, interval: 100};
    return lineTimeline(
      TimeSeriesFixture({values, meta}),
      item => item.confidence === 'low'
    ).timeRanges;
  }

  it('merges consecutive items, each with the items next to it', () => {
    const values = [high(0), low(100), low(200), high(300)];

    expect(lowTimeRanges(values)).toEqual([
      {
        start: 50,
        end: 250,
        data: [
          {previous: values[0], item: values[1], next: values[2]},
          {previous: values[1], item: values[2], next: values[3]},
        ],
      },
    ]);
  });

  it('stops at the ends of the line and at missing values', () => {
    const values = [low(0), high(100), low(200), missing(300), low(400), high(500)];

    expect(lowTimeRanges(values)).toEqual([
      {start: 0, end: 50, data: [{item: values[0], next: values[1]}]},
      {start: 150, end: 200, data: [{previous: values[1], item: values[2]}]},
      {start: 400, end: 450, data: [{item: values[4], next: values[5]}]},
    ]);
  });

  it('skips an item between two missing values, which draws no line', () => {
    expect(lowTimeRanges([missing(0), low(100), missing(200)])).toEqual([]);
    expect(lowTimeRanges([low(0)])).toEqual([]);
  });

  it('never reaches over an item that is not included when items sit close together', () => {
    const values = [low(0), high(40), low(80)];

    expect(lowTimeRanges(values)).toEqual([
      {start: 0, end: 20, data: [{item: values[0], next: values[1]}]},
      {start: 60, end: 80, data: [{previous: values[1], item: values[2]}]},
    ]);
  });
});
