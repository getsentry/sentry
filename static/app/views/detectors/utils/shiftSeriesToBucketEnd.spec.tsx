import {shiftSeriesToBucketEnd} from './shiftSeriesToBucketEnd';

describe('shiftSeriesToBucketEnd', () => {
  const oneHourSeconds = 3600;

  const bucketEndMs = Date.parse('2024-01-01T14:00:00Z');

  it('moves numeric timestamps forward by one interval', () => {
    const bucketStartMs = Date.parse('2024-01-01T13:00:00Z');

    const series = [{seriesName: 'count()', data: [{name: bucketStartMs, value: 5}]}];

    expect(shiftSeriesToBucketEnd(series, oneHourSeconds)).toEqual([
      {seriesName: 'count()', data: [{name: bucketEndMs, value: 5}]},
    ]);
  });

  it('parses date string timestamps before moving them', () => {
    const series = [
      {seriesName: 'count()', data: [{name: '2024-01-01T13:00:00Z', value: 5}]},
    ];

    expect(shiftSeriesToBucketEnd(series, oneHourSeconds)).toEqual([
      {seriesName: 'count()', data: [{name: bucketEndMs, value: 5}]},
    ]);
  });
});
