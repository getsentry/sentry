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
      {timestampPosition: 'start' as const, expected: {start: 10, end: 20}},
      {timestampPosition: 'center' as const, expected: {start: 5, end: 15}},
    ])(
      'covers buckets with the timestamp at their $timestampPosition',
      ({timestampPosition, expected}) => {
        expect(
          DataTimeline.fromTimeSeriesItems(itemsAt(10), {interval: 10, timestampPosition})
            .timeRanges
        ).toEqual([{...expected, data: [{timestamp: 10}]}]);
      }
    );

    it('merges the buckets of consecutive items', () => {
      expect(
        DataTimeline.fromTimeSeriesItems(itemsAt(0, 10, 30), {
          interval: 10,
          timestampPosition: 'center',
        }).timeRanges
      ).toEqual([
        {start: -5, end: 15, data: [{timestamp: 0}, {timestamp: 10}]},
        {start: 25, end: 35, data: [{timestamp: 30}]},
      ]);
    });
  });

  describe('trim', () => {
    const timeline = new DataTimeline([
      {start: 0, end: 10, data: ['a']},
      {start: 20, end: 30, data: ['b']},
      {start: 40, end: 50, data: ['c']},
    ]);

    it('cuts time ranges off, and drops those outside', () => {
      expect(timeline.trim({start: 5, end: 25}).timeRanges).toEqual([
        {start: 5, end: 10, data: ['a']},
        {start: 20, end: 25, data: ['b']},
      ]);
      expect(timeline.trim({start: 10, end: 40}).timeRanges).toEqual([
        {start: 20, end: 30, data: ['b']},
      ]);
    });

    it('does not trim a side that is null', () => {
      expect(timeline.trim({start: null, end: null}).timeRanges).toEqual(
        timeline.timeRanges
      );
      expect(timeline.trim({start: 25, end: null}).start).toBe(25);
      expect(timeline.trim({start: 25, end: null}).end).toBe(50);
    });

    it('stays as it is without time between the start and end', () => {
      expect(timeline.trim({start: 5, end: 5}).timeRanges).toEqual(timeline.timeRanges);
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
