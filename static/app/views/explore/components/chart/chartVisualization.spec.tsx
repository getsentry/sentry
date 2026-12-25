import {TimeSeriesFixture} from 'sentry-fixture/timeSeries';

import {render, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import type {AnnotationCount} from 'sentry/components/charts/annotations/types';
import {ANNOTATION_BAND_SERIES_ID} from 'sentry/components/charts/annotations/useAnnotationBand';
import {BaseChart} from 'sentry/components/charts/baseChart';
import {DurationUnit} from 'sentry/utils/discover/fields';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';
import type {Bars} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/bars';
import {ChartType} from 'sentry/views/insights/common/components/chart';
import type {SortedTimeSeries} from 'sentry/views/insights/common/queries/useSortedTimeSeries';

import {ChartVisualization, useChartInfosPlottables} from './chartVisualization';
import type {ChartInfo} from './types';

jest.mock('sentry/components/charts/baseChart', () => {
  const actual = jest.requireActual('sentry/components/charts/baseChart');
  return {...actual, BaseChart: jest.fn(actual.BaseChart)};
});

function durationSeries(yAxis: string, group?: string): TimeSeries {
  return TimeSeriesFixture({
    yAxis,
    meta: {
      valueType: 'duration',
      valueUnit: DurationUnit.MILLISECOND,
      interval: 1_800_000,
    },
    groupBy: group ? [{key: 'span.description', value: group}] : undefined,
  });
}

function chartInfoFixture(yAxis: string, series: TimeSeries[]): ChartInfo {
  return {
    chartType: ChartType.BAR,
    series,
    timeseriesResult: {} as SortedTimeSeries,
    yAxis,
  };
}

describe('useChartInfosPlottables', () => {
  it('keeps the default labels for a single aggregate', () => {
    const {result} = renderHookWithProviders(() =>
      useChartInfosPlottables([
        chartInfoFixture('p50(span.duration)', [
          durationSeries('p50(span.duration)', 'GET /a'),
          durationSeries('p50(span.duration)', 'GET /b'),
        ]),
      ])
    );

    const plottables = result.current as Bars[];
    expect(plottables.map(plottable => plottable.label)).toEqual(['GET /a', 'GET /b']);
  });

  it('prefixes grouped labels with the aggregate when combined', () => {
    const {result} = renderHookWithProviders(() =>
      useChartInfosPlottables([
        chartInfoFixture('p50(span.duration)', [
          durationSeries('p50(span.duration)', 'GET /a'),
        ]),
        chartInfoFixture('p99(span.duration)', [
          durationSeries('p99(span.duration)', 'GET /a'),
        ]),
      ])
    );

    const plottables = result.current as Bars[];
    expect(plottables.map(plottable => plottable.label)).toEqual([
      'p50(span.duration) : GET /a',
      'p99(span.duration) : GET /a',
    ]);
  });

  it('keeps aggregate labels for ungrouped series when combined', () => {
    const {result} = renderHookWithProviders(() =>
      useChartInfosPlottables([
        chartInfoFixture('p50(span.duration)', [durationSeries('p50(span.duration)')]),
        chartInfoFixture('p99(span.duration)', [durationSeries('p99(span.duration)')]),
      ])
    );

    expect(result.current.map(plottable => (plottable as Bars).label)).toEqual([
      'p50(span.duration)',
      'p99(span.duration)',
    ]);
  });
});

describe('ChartVisualization', () => {
  function annotatedStarts() {
    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const band = series?.find(({id}) => id === ANNOTATION_BAND_SERIES_ID);
    const data = band?.data as Array<{items: AnnotationCount[]; start: number}>;
    return data.filter(bucket => bucket.items.length > 0).map(bucket => bucket.start);
  }

  it('keeps the plotted annotations while the series reload', () => {
    const series = durationSeries('p50(span.duration)');
    const [first, second] = series.values;
    const chartInfo = (isPending: boolean) => ({
      ...chartInfoFixture('p50(span.duration)', [series]),
      timeseriesResult: {isPending} as SortedTimeSeries,
    });
    const countsAt = (start: number): AnnotationCount[] => [
      {category: 'release', count: 1, start},
    ];

    const {rerender} = render(
      <ChartVisualization
        chartInfo={chartInfo(false)}
        annotations={{counts: countsAt(first!.timestamp)}}
      />
    );
    expect(annotatedStarts()).toEqual([first!.timestamp]);

    rerender(
      <ChartVisualization
        chartInfo={chartInfo(true)}
        annotations={{counts: countsAt(second!.timestamp)}}
      />
    );
    expect(annotatedStarts()).toEqual([first!.timestamp]);

    rerender(
      <ChartVisualization
        chartInfo={chartInfo(false)}
        annotations={{counts: countsAt(second!.timestamp)}}
      />
    );
    expect(annotatedStarts()).toEqual([second!.timestamp]);
  });
});
