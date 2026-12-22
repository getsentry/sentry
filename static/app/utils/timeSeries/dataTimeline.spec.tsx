import {DataTimeline} from './dataTimeline';

function timeSeriesAt(...timestamps: number[]) {
  return {meta: {interval: 10}, values: timestamps.map(timestamp => ({timestamp}))};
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

  describe('fromTimeSeries', () => {
    it('centers buckets on their timestamps, within the time series', () => {
      expect(DataTimeline.fromTimeSeries(timeSeriesAt(0, 10, 30)).timeRanges).toEqual([
        {start: 0, end: 15, data: [{timestamp: 0}, {timestamp: 10}]},
        {start: 25, end: 30, data: [{timestamp: 30}]},
      ]);
    });

    it('covers only the included buckets, but stops at the whole time series', () => {
      expect(
        DataTimeline.fromTimeSeries(
          timeSeriesAt(0, 10, 20),
          ({timestamp}) => timestamp !== 10
        ).timeRanges
      ).toEqual([
        {start: 0, end: 5, data: [{timestamp: 0}]},
        {start: 15, end: 20, data: [{timestamp: 20}]},
      ]);
    });

    it('keeps the full width of a lone bucket', () => {
      expect(DataTimeline.fromTimeSeries(timeSeriesAt(10)).timeRanges).toEqual([
        {start: 5, end: 15, data: [{timestamp: 10}]},
      ]);
    });

    it('is empty without buckets', () => {
      const timeline = DataTimeline.fromTimeSeries(timeSeriesAt());

      expect(timeline.isEmpty).toBe(true);
      expect(timeline.start).toBeNull();
      expect(timeline.end).toBeNull();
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
      {start: 0, end: 10, data: []},
      {start: 20, end: 25, data: []},
    ]);

    expect(part.shareOf(new DataTimeline([{start: 0, end: 60, data: []}]))).toBe(0.25);
    expect(part.shareOf(new DataTimeline([]))).toBe(0);
  });

  it('finds the time range at a timestamp, including its start but not its end', () => {
    const timeline = new DataTimeline([{start: 10, end: 20, data: ['a']}]);

    expect(timeline.at(10)).toEqual({start: 10, end: 20, data: ['a']});
    expect(timeline.at(20)).toBeUndefined();
  });
});
