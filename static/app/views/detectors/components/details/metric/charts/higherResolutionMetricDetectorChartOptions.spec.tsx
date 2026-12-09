import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {ThemeFixture} from 'sentry-fixture/theme';

import {getHigherResolutionMetricDetectorChartOption} from './higherResolutionMetricDetectorChartOptions';

const theme = ThemeFixture();

const detector = MetricDetectorFixture();

const intervalMs = detector.dataSources[0].queryObj.snubaQuery.timeWindow * 1000;

const firstBucketStartMs = Date.parse('2024-01-01T00:00:00Z');

const timeseriesData = [
  {
    seriesName: 'count()',
    data: [
      {name: firstBucketStartMs, value: 3},
      {name: firstBucketStartMs + intervalMs, value: 5},
    ],
  },
];

describe('getHigherResolutionMetricDetectorChartOption', () => {
  it('returns the metric series and its y-axis with no additional series, axes or grid', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    expect(chartOption).toEqual({
      series: expect.arrayContaining([expect.objectContaining({seriesName: 'count()'})]),
      additionalSeries: [],
      yAxis: expect.objectContaining({axisLabel: {formatter: expect.any(Function)}}),
      additionalYAxes: [],
      xAxis: {},
      grid: {},
    });
  });

  it('shifts data points to the end of their bucket', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    const timestamps = chartOption.series[0]!.data.map(point => point.name);

    expect(timestamps).toEqual([
      firstBucketStartMs + intervalMs,
      firstBucketStartMs + intervalMs * 2,
    ]);
  });
});
