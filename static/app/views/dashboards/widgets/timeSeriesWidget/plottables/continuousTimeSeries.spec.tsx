import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import type {DataTimeline} from 'sentry/utils/timeSeries/dataTimeline';
import type {
  TimeSeriesItem,
  TimeSeriesValueUnit,
} from 'sentry/views/dashboards/widgets/common/types';

import {ContinuousTimeSeries} from './continuousTimeSeries';
import type {Plottable} from './plottable';

describe('ContinuousTimeSeries', () => {
  describe('labelSuffix', () => {
    it.each([
      {alias: undefined, groupBy: undefined, expectedLabel: 'avg(span.duration)'},
      {alias: 'Duration', groupBy: undefined, expectedLabel: 'Duration'},
      {alias: undefined, groupBy: [{key: 'span.op', value: 'db'}], expectedLabel: 'db'},
    ])('keeps $expectedLabel separate from transformations', config => {
      const series = TimeSeriesFixture({
        yAxis: 'avg(span.duration)',
        groupBy: config.groupBy,
        requestedTransformations: ['fill(linear)', 'smooth(sma,5)'],
      });
      const plottable = new Dots(series, {alias: config.alias});

      expect(plottable.label).toBe(config.expectedLabel);
      expect(plottable.labelSuffix).toBe('fill(linear) → smooth(sma,5)');
    });
  });

  describe('isEmpty', () => {
    it('marks normal plottables as not empty', () => {
      const timeSeries = TimeSeriesFixture();

      const plottable = new Dots(timeSeries);

      expect(plottable.isEmpty).toBeFalsy();
    });

    it('marks empty series as empty', () => {
      const timeSeries = TimeSeriesFixture({values: []});

      const plottable = new Dots(timeSeries);

      expect(plottable.isEmpty).toBeTruthy();
    });

    it('marks series of all nulls as empty', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {
            value: null,
            timestamp: 1729796400000, // '2024-10-24T15:00:00-04:00'
          },
          {
            value: null,
            timestamp: 1729798200000, // '2024-10-24T15:30:00-04:00'
          },
        ],
      });

      const plottable = new Dots(timeSeries);

      expect(plottable.isEmpty).toBeTruthy();
    });
  });

  describe('needsColor', () => {
    it('says that plottables with color config do not need color', () => {
      const timeSeries = TimeSeriesFixture();

      const plottable = new Dots(timeSeries, {color: 'red'});

      expect(plottable.needsColor).toBeFalsy();
    });

    it('says that plottables with no color config need color', () => {
      const timeSeries = TimeSeriesFixture();

      const plottable = new Dots(timeSeries);

      expect(plottable.needsColor).toBeTruthy();
    });
  });

  describe('start/end', () => {
    it('sets start and end to null if there is not data', () => {
      const timeSeries = TimeSeriesFixture({values: []});

      const plottable = new Dots(timeSeries);

      expect(plottable.start).toBeNull();
      expect(plottable.end).toBeNull();
    });

    it('sets start and end to the same date if only one data point exists', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {
            value: 10,
            timestamp: 1729796400000, // '2024-10-24T15:00:00-04:00'
          },
        ],
      });

      const plottable = new Dots(timeSeries);

      expect(plottable.start).toBe(1729796400000);
      expect(plottable.end).toBe(1729796400000);
    });

    it('returns the start and end if available', () => {
      const timeSeries = TimeSeriesFixture();

      const plottable = new Dots(timeSeries);

      expect(plottable.start).toBe(1729796400000);
      expect(plottable.end).toBe(1729798200000);
    });
  });

  describe('confidence', () => {
    it('is full when no points are sampled', () => {
      expect(new Dots(TimeSeriesFixture()).confidence).toBe('full');

      const unsampled = TimeSeriesFixture({
        values: [
          {timestamp: 1, value: 1, sampleRate: 1, confidence: 'high'},
          {timestamp: 2, value: 2, sampleRate: 1, confidence: 'high'},
        ],
      });
      expect(new Dots(unsampled).confidence).toBe('full');
    });

    it('is high when some points are sampled but none are low confidence', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {timestamp: 1, value: 1, sampleRate: 1, confidence: 'high'},
          {timestamp: 2, value: 2, sampleRate: 0.5, confidence: 'high'},
        ],
      });
      expect(new Dots(timeSeries).confidence).toBe('high');
    });

    it('is mixed when some points are low confidence', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {timestamp: 1, value: 1, sampleRate: 0.5, confidence: 'high'},
          {timestamp: 2, value: 2, sampleRate: 0.01, confidence: 'low'},
        ],
      });
      expect(new Dots(timeSeries).confidence).toBe('mixed');
    });

    it('is low when every point is low confidence', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {timestamp: 1, value: 1, sampleRate: 0.01, confidence: 'low'},
          {timestamp: 2, value: 2, sampleRate: 0.01, confidence: 'low'},
        ],
      });
      expect(new Dots(timeSeries).confidence).toBe('low');
    });

    it('counts extrapolated points with null confidence as low confidence', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {timestamp: 1, value: 1, sampleRate: 0.5, confidence: 'high'},
          {timestamp: 2, value: 2, sampleRate: 0.01, confidence: null},
        ],
      });
      expect(new Dots(timeSeries).confidence).toBe('mixed');
    });

    it('ignores points without a value', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {timestamp: 1, value: 1, sampleRate: 0.01, confidence: 'low'},
          {timestamp: 2, value: null, sampleRate: 1, confidence: 'high'},
        ],
      });
      expect(new Dots(timeSeries).confidence).toBe('low');
    });

    it('ignores low confidence in incomplete points', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {
            timestamp: 1,
            value: 1,
            sampleRate: 0.5,
            confidence: 'high',
            incomplete: false,
          },
          {timestamp: 2, value: 2, sampleRate: 0.01, confidence: 'low', incomplete: true},
        ],
      });
      expect(new Dots(timeSeries).confidence).toBe('high');
    });

    it('is low when every complete point is low confidence', () => {
      const timeSeries = TimeSeriesFixture({
        values: [
          {
            timestamp: 1,
            value: 1,
            sampleRate: 0.01,
            confidence: 'low',
            incomplete: false,
          },
          {timestamp: 2, value: 2, sampleRate: 1, confidence: 'high', incomplete: true},
        ],
      });
      expect(new Dots(timeSeries).confidence).toBe('low');
    });
  });

  describe('timelines', () => {
    const interval = 1_000;

    function timesOf({timeRanges}: DataTimeline<unknown>) {
      return timeRanges.map(({start, end}) => ({start, end}));
    }

    function timeSeriesWith(items: Array<Partial<TimeSeriesItem>>) {
      return new Dots(
        TimeSeriesFixture({
          meta: {valueType: 'number', valueUnit: null, interval},
          values: items.map((item, index) => ({
            timestamp: index * interval,
            value: 1,
            ...item,
          })),
        })
      );
    }

    it('covers half an interval either side of each low confidence bucket, within the series', () => {
      const plottable = timeSeriesWith([
        {},
        {confidence: 'low'},
        {},
        {confidence: 'low'},
      ]);

      expect(timesOf(plottable.lowConfidenceTimeline)).toEqual([
        {start: 500, end: 1_500},
        {start: 2_500, end: 3_000},
      ]);
    });

    it('merges consecutive low confidence buckets', () => {
      const plottable = timeSeriesWith([
        {},
        {confidence: 'low'},
        {confidence: 'low'},
        {confidence: 'low'},
        {},
      ]);

      expect(timesOf(plottable.lowConfidenceTimeline)).toEqual([
        {start: 500, end: 3_500},
      ]);
    });

    it('keeps the full width of a lone bucket', () => {
      const plottable = timeSeriesWith([{confidence: 'low'}]);

      expect(timesOf(plottable.lowConfidenceTimeline)).toEqual([{start: -500, end: 500}]);
    });

    it('ignores high, null, empty, and incomplete buckets', () => {
      const plottable = timeSeriesWith([
        {confidence: 'high'},
        {confidence: null},
        {confidence: 'low', value: null},
        {confidence: 'low', incomplete: true},
      ]);

      expect(timesOf(plottable.lowConfidenceTimeline)).toEqual([]);
    });

    it('covers complete buckets, including empty ones, in completeTimeline', () => {
      const plottable = timeSeriesWith([
        {confidence: 'high'},
        {confidence: 'low'},
        {value: null},
        {confidence: 'low'},
        {incomplete: true},
      ]);

      expect(timesOf(plottable.completeTimeline)).toEqual([{start: 0, end: 3_500}]);
    });

    describe('lowConfidenceLineTimeline', () => {
      function lineTimeRanges(items: Array<Partial<TimeSeriesItem>>) {
        const plottable = timeSeriesWith(items);
        const {values} = plottable.timeSeries;
        return {values, timeRanges: plottable.lowConfidenceLineTimeline(null).timeRanges};
      }

      it('merges consecutive items, each with the items next to it', () => {
        const {values, timeRanges} = lineTimeRanges([
          {},
          {confidence: 'low'},
          {confidence: 'low'},
          {},
        ]);

        expect(timeRanges).toEqual([
          {
            start: 500,
            end: 2_500,
            data: [
              {previous: values[0], item: values[1], next: values[2]},
              {previous: values[1], item: values[2], next: values[3]},
            ],
          },
        ]);
      });

      it('stops at the ends of the line and at missing values', () => {
        const {values, timeRanges} = lineTimeRanges([
          {confidence: 'low'},
          {},
          {confidence: 'low'},
          {value: null},
          {confidence: 'low'},
          {},
        ]);

        expect(timeRanges).toEqual([
          {start: 0, end: 500, data: [{item: values[0], next: values[1]}]},
          {start: 1_500, end: 2_000, data: [{previous: values[1], item: values[2]}]},
          {start: 4_000, end: 4_500, data: [{item: values[4], next: values[5]}]},
        ]);
      });

      it('skips an item that no line connects to', () => {
        const {timeRanges} = lineTimeRanges([
          {value: null},
          {confidence: 'low'},
          {value: null},
        ]);

        expect(timeRanges).toEqual([]);
        expect(lineTimeRanges([{confidence: 'low'}]).timeRanges).toEqual([]);
      });

      it('reaches no further than halfway to items closer than an interval', () => {
        const {timeRanges} = lineTimeRanges([
          {timestamp: 0, confidence: 'low'},
          {timestamp: 400},
          {timestamp: 800, confidence: 'low'},
        ]);

        expect(timeRanges).toEqual([
          expect.objectContaining({start: 0, end: 200}),
          expect.objectContaining({start: 600, end: 800}),
        ]);
      });
    });
  });

  describe('aggregates', () => {
    it.each([
      {yAxis: 'p95(span.duration)', expected: ['p95']},
      {yAxis: 'count()', expected: ['count']},
      {yAxis: 'count_unique_if(`span.op:db`,user)', expected: ['count_unique']},
      {yAxis: 'span.duration', expected: []},
      {
        yAxis: 'equation|count() / count_unique(user) + count()',
        expected: ['count', 'count_unique'],
      },
      {yAxis: 'equation|max_if(`span.op:db`,span.duration) * 2', expected: ['max']},
    ])('is $expected for $yAxis', ({yAxis, expected}) => {
      const plottable = new Dots(TimeSeriesFixture({yAxis}));
      expect(plottable.aggregates).toEqual(expected);
    });
  });

  describe('name', () => {
    it('name is properly formatted', () => {
      const timeSeries = TimeSeriesFixture({
        groupBy: [{key: 'release', value: 'v0.0.2'}],
      });

      const plottable = new Dots(timeSeries);
      expect(plottable.name).toBe('eps() : release : v0.0.2');
    });
  });
});

class Dots extends ContinuousTimeSeries implements Plottable {
  // Public for the tests
  override lowConfidenceLineTimeline(unit: TimeSeriesValueUnit) {
    return super.lowConfidenceLineTimeline(unit);
  }

  toSeries(_plottingOptions: any) {
    return [createLineSeries({})];
  }
}
