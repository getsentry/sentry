import {TimeRanges} from './timeRanges';

describe('TimeRanges', () => {
  it('sorts and merges ranges that overlap or touch', () => {
    expect(
      new TimeRanges([
        {start: 50, end: 60},
        {start: 10, end: 20},
        {start: 20, end: 30},
      ]).ranges
    ).toEqual([
      {start: 10, end: 30},
      {start: 50, end: 60},
    ]);
  });

  describe('fromBuckets', () => {
    it('starts each bucket at its timestamp', () => {
      expect(
        TimeRanges.fromBuckets([0, 10, 30], {alignment: 'start', interval: 10}).ranges
      ).toEqual([
        {start: 0, end: 20},
        {start: 30, end: 40},
      ]);
    });

    it('centers each bucket on its timestamp', () => {
      expect(
        TimeRanges.fromBuckets([0, 10, 30], {alignment: 'center', interval: 10}).ranges
      ).toEqual([
        {start: -5, end: 15},
        {start: 25, end: 35},
      ]);
    });

    it('stops buckets at the bounds, dropping those outside', () => {
      expect(
        TimeRanges.fromBuckets([0, 30, 50], {
          alignment: 'center',
          interval: 10,
          bounds: {start: 0, end: 30},
        }).ranges
      ).toEqual([
        {start: 0, end: 5},
        {start: 25, end: 30},
      ]);
    });
  });

  it('unions time ranges', () => {
    expect(
      TimeRanges.union([
        new TimeRanges([{start: 0, end: 10}]),
        new TimeRanges([
          {start: 5, end: 15},
          {start: 20, end: 30},
        ]),
      ]).ranges
    ).toEqual([
      {start: 0, end: 15},
      {start: 20, end: 30},
    ]);
  });

  it('adds up the time covered', () => {
    const timeRanges = new TimeRanges([
      {start: 0, end: 10},
      {start: 20, end: 25},
    ]);

    expect(timeRanges.duration).toBe(15);
    expect(new TimeRanges([]).isEmpty).toBe(true);
  });

  it('finds the range a timestamp falls in, including its start but not its end', () => {
    const timeRanges = new TimeRanges([{start: 10, end: 20}]);

    expect(timeRanges.find(10)).toEqual({start: 10, end: 20});
    expect(timeRanges.find(20)).toBeUndefined();
  });
});
