import {ThemeFixture} from 'sentry-fixture/theme';

import {act, render, waitFor} from 'sentry-test/reactTestingLibrary';

import type {
  AnnotationCount,
  AnnotationItem,
} from 'sentry/components/charts/annotations/types';
import {BaseChart} from 'sentry/components/charts/baseChart';
import {ANNOTATION_MARKERS_SERIES_ID} from 'sentry/components/charts/markers/useAnnotationMarkers';
import {trackAnalytics} from 'sentry/utils/analytics';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {getAnnotationCategoryColors} from './annotationCategoryColors';
import {
  AnnotationsChart,
  annotationsToSeries,
  clipFocus,
  getAnnotationBucket,
} from './annotationsChart';

jest.mock('sentry/utils/analytics');
jest.mock('sentry/components/charts/baseChart', () => ({BaseChart: jest.fn(() => null)}));

function bucket(
  category: AnnotationCount['category'],
  start: number,
  count = 1
): AnnotationCount {
  return {category, start, count};
}

describe('annotationsToSeries', () => {
  it('returns an empty object for no annotations', () => {
    expect(annotationsToSeries([], 60_000, {start: 0, end: 240_000})).toEqual({});
  });

  it('sums each category per bar, zerofilled across the time range', () => {
    const series = annotationsToSeries(
      [
        // Before the time range, so it counts in the first bar
        bucket('release', -600_000),
        bucket('release', 60_000),
        bucket('release', 90_000),
        bucket('release', 180_000),
        bucket('feature_flag_change', 120_000, 3),
      ],
      60_000,
      {start: 30_000, end: 300_000}
    );

    expect(series.release).toEqual({
      yAxis: 'Releases',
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
      {timestamp: 120_000, value: 3},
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

  it('widens the focus to whole bars', () => {
    expect(clipFocus({start: 90_000, end: 150_000}, 60_000, timeRange)).toEqual({
      start: 60_000,
      end: 180_000,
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
        counts={[bucket('custom', MINUTE), bucket('custom', 120 * MINUTE)]}
        pinned={[]}
        colors={getAnnotationCategoryColors(ThemeFixture())}
        dataset={DiscoverDatasets.SPANS}
        source="explore"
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

  it('shades a hovered chip with annotations and focuses it on click', async () => {
    const HOUR = 3_600_000;
    const {router} = render(
      <AnnotationsChart
        counts={[
          bucket('custom', 2 * HOUR),
          bucket('release', 2 * HOUR + 1),
          bucket('custom', 2 * HOUR + 2, 2),
          bucket('custom', 4 * HOUR),
        ]}
        pinned={[]}
        colors={getAnnotationCategoryColors(ThemeFixture())}
        dataset={DiscoverDatasets.SPANS}
        source="explore"
        interval="1h"
        timeRange={{start: 0, end: 6 * HOUR}}
      />
    );
    const chartProps = () => jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const seriesIndex = (predicate: (series: any) => boolean) =>
      [chartProps().series].flat().findIndex(predicate);
    const barsIndex = seriesIndex(({name}) => name === 'Releases');
    const hoverIndex = () => seriesIndex(({id}) => id === 'hover');
    const hover = (dataIndex: number, event: 'onHighlight' | 'onDownplay') =>
      act(() =>
        chartProps()[event]?.(
          {batch: [{seriesIndex: barsIndex, dataIndex}]} as any,
          {} as any
        )
      );

    hover(1, 'onHighlight');
    expect(hoverIndex()).toBe(-1);

    hover(2, 'onHighlight');
    expect([chartProps().series].flat()[hoverIndex()]?.data).toEqual([[2 * HOUR]]);

    act(() =>
      chartProps().onClick?.({seriesIndex: hoverIndex(), dataIndex: 0} as any, {} as any)
    );
    await waitFor(() =>
      expect(router.location.query).toMatchObject({
        contextStart: String(2 * HOUR),
        contextEnd: String(3 * HOUR),
      })
    );
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.chart_context.annotation_chart_clicked',
      expect.objectContaining({
        dataset: DiscoverDatasets.SPANS,
        source: 'explore',
        element: 'chip',
        categories: ['release', 'custom'],
        annotation_count: 4,
      })
    );

    hover(2, 'onDownplay');
    expect(hoverIndex()).toBe(-1);
  });

  it('focuses the bucket of a clicked pinned marker and tracks its contents', async () => {
    const HOUR = 3_600_000;
    const pinned: AnnotationItem = {
      id: 'timeseriesAnnotation:1',
      kind: 'timeseriesAnnotation',
      category: 'infrastructure_change',
      start: 4 * HOUR,
      title: 'Span ingestion outage',
      pinned: true,
    };
    const {router} = render(
      <AnnotationsChart
        counts={[bucket('infrastructure_change', 4 * HOUR)]}
        pinned={[pinned]}
        colors={getAnnotationCategoryColors(ThemeFixture())}
        dataset={DiscoverDatasets.OURLOGS}
        source="dashboards"
        interval="1h"
        timeRange={{start: 0, end: 6 * HOUR}}
      />
    );

    act(() =>
      jest
        .mocked(BaseChart)
        .mock.calls.at(-1)![0]
        .onClick?.(
          {seriesId: ANNOTATION_MARKERS_SERIES_ID, dataIndex: 0} as any,
          {} as any
        )
    );

    await waitFor(() =>
      expect(router.location.query).toMatchObject({
        contextStart: String(4 * HOUR),
        contextEnd: String(5 * HOUR),
      })
    );
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.chart_context.annotation_chart_clicked',
      expect.objectContaining({
        dataset: DiscoverDatasets.OURLOGS,
        source: 'dashboards',
        element: 'marker',
        categories: ['infrastructure_change'],
        annotation_count: 1,
      })
    );
  });
});
