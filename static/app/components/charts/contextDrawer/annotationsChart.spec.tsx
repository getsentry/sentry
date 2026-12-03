import {ThemeFixture} from 'sentry-fixture/theme';

import {render} from 'sentry-test/reactTestingLibrary';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {BaseChart} from 'sentry/components/charts/baseChart';

import {getAnnotationCategoryColors} from './annotationCategoryColors';
import {
  AnnotationsChart,
  annotationsToSeries,
  clipFocus,
  getAnnotationBucket,
} from './annotationsChart';

jest.mock('sentry/components/charts/baseChart', () => ({BaseChart: jest.fn(() => null)}));

function annotation(category: AnnotationItem['category'], start: number): AnnotationItem {
  return {
    id: `${category}:${start}`,
    kind: 'timeseriesAnnotation',
    category,
    start,
    title: '',
  };
}

describe('annotationsToSeries', () => {
  it('returns an empty object for no annotations', () => {
    expect(annotationsToSeries([], 60_000, {start: 0, end: 240_000})).toEqual({});
  });

  it('counts each category per bucket, zerofilled across the time range', () => {
    const series = annotationsToSeries(
      [
        // Started before the time range, so it counts in the first bucket
        annotation('release', -600_000),
        annotation('release', 60_000),
        annotation('release', 119_999),
        annotation('release', 180_000),
        annotation('feature_flag_change', 120_000),
      ],
      60_000,
      {start: 30_000, end: 300_000}
    );

    expect(series.release).toEqual({
      yAxis: 'Release',
      meta: {valueType: 'integer', valueUnit: null, interval: 60_000},
      values: [
        {timestamp: 0, value: 1},
        {timestamp: 60_000, value: 2},
        {timestamp: 120_000, value: 0},
        {timestamp: 180_000, value: 1},
        {timestamp: 240_000, value: 0},
      ],
    });
    expect(series.feature_flag_change!.values).toEqual([
      {timestamp: 0, value: 0},
      {timestamp: 60_000, value: 0},
      {timestamp: 120_000, value: 1},
      {timestamp: 180_000, value: 0},
      {timestamp: 240_000, value: 0},
    ]);
  });
});

describe('clipFocus', () => {
  const timeRange = {start: 30_000, end: 300_000};

  it('clips the focus to the buckets of the time range', () => {
    expect(clipFocus({start: -600_000, end: 120_000}, 60_000, timeRange)).toEqual({
      start: 0,
      end: 120_000,
    });
  });

  it('drops a focus outside the time range', () => {
    expect(clipFocus({start: -600_000, end: -300_000}, 60_000, timeRange)).toBeNull();
  });
});

describe('getAnnotationBucket', () => {
  it('gives the bucket an annotation counts in, clamped to the time range', () => {
    const timeRange = {start: 30_000, end: 300_000};

    expect(getAnnotationBucket(150_000, 60_000, timeRange)).toBe(120_000);
    expect(getAnnotationBucket(-600_000, 60_000, timeRange)).toBe(0);
    expect(getAnnotationBucket(900_000, 60_000, timeRange)).toBe(240_000);
  });
});

describe('AnnotationsChart', () => {
  it('draws one bar per annotations band chip, on multiples of the chip duration', () => {
    const MINUTE = 60_000;
    // 120 one-minute bars make two-bar chips, and starting on an odd minute
    // leaves a partial chip at each end
    render(
      <AnnotationsChart
        items={[annotation('custom', MINUTE), annotation('custom', 120 * MINUTE)]}
        colors={getAnnotationCategoryColors(ThemeFixture())}
        interval="1m"
        timeRange={{start: MINUTE, end: 121 * MINUTE}}
      />
    );

    const [bars] = [jest.mocked(BaseChart).mock.calls.at(-1)![0].series].flat() as any[];
    const points = bars.data.map(({value}: any) => value);
    expect(points).toHaveLength(61);
    expect(points[0]).toEqual([0, 1]);
    expect(points.at(-1)).toEqual([120 * MINUTE, 1]);
  });
});
