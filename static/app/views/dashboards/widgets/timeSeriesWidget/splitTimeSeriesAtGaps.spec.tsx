import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {splitTimeSeriesAtGaps} from './splitTimeSeriesAtGaps';

describe('splitTimeSeriesAtGaps', () => {
  it('splits a time series at its missing values', () => {
    const timeSeries = TimeSeriesFixture({
      values: [
        {timestamp: 0, value: null},
        {timestamp: 1, value: 1},
        {timestamp: 2, value: 2},
        {timestamp: 3, value: null},
        {timestamp: 4, value: null},
        {timestamp: 5, value: 5},
      ],
    });

    const pieces = splitTimeSeriesAtGaps(timeSeries);

    expect(pieces.map(({values}) => values.map(({timestamp}) => timestamp))).toEqual([
      [1, 2],
      [5],
    ]);
    expect(pieces[0]?.yAxis).toBe(timeSeries.yAxis);
  });
});
