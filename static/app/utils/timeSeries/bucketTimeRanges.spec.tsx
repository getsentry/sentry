import {bucketTimeRanges} from './bucketTimeRanges';

describe('bucketTimeRanges', () => {
  it('starts each bucket at its timestamp, merging buckets that touch', () => {
    expect(bucketTimeRanges([30, 0, 10], {alignment: 'start', interval: 10})).toEqual([
      {start: 0, end: 20},
      {start: 30, end: 40},
    ]);
  });

  it('centers each bucket on its timestamp', () => {
    expect(bucketTimeRanges([0, 10, 30], {alignment: 'center', interval: 10})).toEqual([
      {start: -5, end: 15},
      {start: 25, end: 35},
    ]);
  });

  it('stops buckets at the bounds, dropping those outside', () => {
    expect(
      bucketTimeRanges([0, 30, 50], {
        alignment: 'center',
        interval: 10,
        bounds: {start: 0, end: 30},
      })
    ).toEqual([
      {start: 0, end: 5},
      {start: 25, end: 30},
    ]);
  });
});
