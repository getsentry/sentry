import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {ThemeFixture} from 'sentry-fixture/theme';

import {getHigherResolutionMetricDetectorChartOption} from './higherResolutionMetricDetectorChartOptions';

describe('getHigherResolutionMetricDetectorChartOption', () => {
  it('returns the metric series and its y-axis with no additional series, axes or grid', () => {
    const detector = MetricDetectorFixture();

    const timeseriesData = [
      {
        seriesName: 'count()',
        data: [
          {name: Date.parse('2024-01-01T00:00:00Z'), value: 3},
          {name: Date.parse('2024-01-01T00:01:00Z'), value: 5},
        ],
      },
    ];

    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      ThemeFixture()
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
});
