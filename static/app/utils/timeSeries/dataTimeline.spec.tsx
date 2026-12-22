import {DataTimeline} from './dataTimeline';

function itemsAt(...timestamps: number[]) {
  return timestamps.map(timestamp => ({timestamp}));
}

describe('DataTimeline', () => {
  it('sorts time ranges, and merges those that overlap or touch with their data', () => {
    expect(
      new DataTimeline([
        {start: 50, end: 60, data: ['d']},
        {start: 10, end: 20, data: ['a']},
        {start: 20, end: 30, data: ['b']},
        {start: 25, end: 28, data: ['c']},
      ]).timeRanges
    ).toEqual([
      {start: 10, end: 30, data: ['a', 'b', 'c']},
      {start: 50, end: 60, data: ['d']},
    ]);
  });

  it('holds time ranges without data', () => {
    expect(
      new DataTimeline([
        {start: 0, end: 10},
        {start: 5, end: 20},
      ]).timeRanges
    ).toEqual([{start: 0, end: 20, data: []}]);
  });

  it('is empty without time ranges', () => {
    const timeline = new DataTimeline([]);

    expect(timeline.isEmpty).toBe(true);
    expect(timeline.start).toBeNull();
    expect(timeline.end).toBeNull();
  });

  it('does not change the time ranges it was given', () => {
    const timeRanges = [
      {start: 0, end: 10, data: ['a']},
      {start: 5, end: 20, data: ['b']},
    ];

    expect(new DataTimeline(timeRanges).timeRanges).toHaveLength(1);
    expect(timeRanges).toEqual([
      {start: 0, end: 10, data: ['a']},
      {start: 5, end: 20, data: ['b']},
    ]);
  });

  describe('fromTimeSeriesItems', () => {
    it.each([
      {alignment: 'start' as const, expected: {start: 10, end: 20}},
      {alignment: 'center' as const, expected: {start: 5, end: 15}},
    ])('aligns buckets to the $alignment', ({alignment, expected}) => {
      expect(
        DataTimeline.fromTimeSeriesItems(itemsAt(10), {interval: 10, alignment})
          .timeRanges
      ).toEqual([{...expected, data: [{timestamp: 10}]}]);
    });

    it('merges the buckets of consecutive items', () => {
      expect(
        DataTimeline.fromTimeSeriesItems(itemsAt(0, 10, 30), {
          interval: 10,
          alignment: 'center',
        }).timeRanges
      ).toEqual([
        {start: -5, end: 15, data: [{timestamp: 0}, {timestamp: 10}]},
        {start: 25, end: 35, data: [{timestamp: 30}]},
      ]);
    });

    it('cuts buckets off at the bounds', () => {
      expect(
        DataTimeline.fromTimeSeriesItems(itemsAt(0, 20), {
          interval: 10,
          alignment: 'center',
          bounds: {start: 0, end: 20},
        }).timeRanges
      ).toEqual([
        {start: 0, end: 5, data: [{timestamp: 0}]},
        {start: 15, end: 20, data: [{timestamp: 20}]},
      ]);
    });

    it('keeps the full width of the only bucket in a series', () => {
      expect(
        DataTimeline.fromTimeSeriesItems(itemsAt(10), {
          interval: 10,
          alignment: 'center',
          bounds: {start: 10, end: 10},
        }).timeRanges
      ).toEqual([{start: 5, end: 15, data: [{timestamp: 10}]}]);
    });
  });

  it('unions timelines and their data', () => {
    const timeline = DataTimeline.union([
      new DataTimeline([{start: 5, end: 15, data: ['b']}]),
      new DataTimeline([
        {start: 0, end: 10, data: ['a']},
        {start: 20, end: 30, data: ['c']},
      ]),
    ]);

    expect(timeline.timeRanges).toEqual([
      {start: 0, end: 15, data: ['a', 'b']},
      {start: 20, end: 30, data: ['c']},
    ]);
    expect(timeline.start).toBe(0);
    expect(timeline.end).toBe(30);
  });

  it('compares the time it covers to another timeline', () => {
    const part = new DataTimeline([
      {start: 0, end: 10},
      {start: 20, end: 25},
    ]);

    expect(part.shareOf(new DataTimeline([{start: 0, end: 60}]))).toBe(0.25);
    expect(part.shareOf(new DataTimeline([]))).toBe(0);
  });

  it('finds the time range at a timestamp, including its start but not its end', () => {
    const timeline = new DataTimeline([{start: 10, end: 20, data: ['a']}]);

    expect(timeline.at(10)).toEqual({start: 10, end: 20, data: ['a']});
    expect(timeline.at(20)).toBeUndefined();
  });
});
