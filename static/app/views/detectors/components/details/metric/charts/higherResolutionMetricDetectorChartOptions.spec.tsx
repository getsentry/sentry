import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {ThemeFixture} from 'sentry-fixture/theme';

import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';

import {getHigherResolutionMetricDetectorChartOption} from './higherResolutionMetricDetectorChartOptions';

const theme = ThemeFixture();

const detector = MetricDetectorFixture({
  conditionGroup: {
    id: '1',
    logicType: DataConditionGroupLogicType.ANY,
    conditions: [
      {
        id: '1',
        type: DataConditionType.GREATER,
        comparison: 10,
        conditionResult: DetectorPriorityLevel.MEDIUM,
      },
      {
        id: '2',
        type: DataConditionType.GREATER,
        comparison: 20,
        conditionResult: DetectorPriorityLevel.HIGH,
      },
      {
        id: '3',
        type: DataConditionType.LESS_OR_EQUAL,
        comparison: 10,
        conditionResult: DetectorPriorityLevel.OK,
      },
    ],
  },
});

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
  it('returns the metric series and its y-axis with no additional axes or grid', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    expect(chartOption).toEqual({
      series: expect.arrayContaining([expect.objectContaining({seriesName: 'count()'})]),
      additionalSeries: expect.any(Array),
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

  it('draws threshold lines and bands for static detectors', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    expect(chartOption.additionalSeries).toEqual([
      expect.objectContaining({markLine: expect.objectContaining({data: [{yAxis: 10}]})}),
      expect.objectContaining({markLine: expect.objectContaining({data: [{yAxis: 20}]})}),
      expect.objectContaining({
        markArea: expect.objectContaining({data: [[{yAxis: -Infinity}, {yAxis: 10}]]}),
      }),
      expect.objectContaining({
        markArea: expect.objectContaining({data: [[{yAxis: 10}, {yAxis: 20}]]}),
      }),
      expect.objectContaining({
        markArea: expect.objectContaining({data: [[{yAxis: 20}, {yAxis: Infinity}]]}),
      }),
    ]);
  });

  it('raises the y-axis to the highest threshold when the metric stays below it', () => {
    const chartOption = getHigherResolutionMetricDetectorChartOption(
      {detector, timeseriesData},
      theme
    );

    expect(chartOption.yAxis.max).toBe(20);
  });
});
