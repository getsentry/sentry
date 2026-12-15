import {
  MetricDetectorFixture,
  SnubaQueryDataSourceFixture,
} from 'sentry-fixture/detectors';
import {
  GroupOpenPeriodActivityFixture,
  GroupOpenPeriodFixture,
} from 'sentry-fixture/groupOpenPeriod';
import {SessionsFieldFixture} from 'sentry-fixture/sessions';
import {ThemeFixture} from 'sentry-fixture/theme';

import {SessionFieldWithOperation} from 'sentry/types/organization';
import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import {
  AlertRuleSensitivity,
  AlertRuleThresholdType,
  Dataset,
  SessionsAggregate,
} from 'sentry/views/alerts/rules/metric/types';

import {makeMetricDetectorCharts} from './metricDetector';
import {ChartType} from './types';

const metricDetectorCharts = makeMetricDetectorCharts(ThemeFixture());

function findChart(chartType: ChartType) {
  return metricDetectorCharts.find(chart => chart.key === chartType)!;
}

const eventsChartData = {
  detector: MetricDetectorFixture(),
  timeseriesData: [{seriesName: 'count()', data: [{name: 1650571200000, value: 3}]}],
  openPeriods: [],
};

const ongoingOpenPeriod = GroupOpenPeriodFixture({
  start: '2022-04-21T20:01:00Z',
  end: null,
  isOpen: true,
  activities: [
    GroupOpenPeriodActivityFixture({
      type: 'opened',
      value: 'high',
      dateCreated: '2022-04-21T20:01:00Z',
    }),
  ],
});

const latestEvaluationChartData = {
  ...eventsChartData,
  latestEvaluation: {timestampMs: 1650571290000, value: 9},
};

const eventsChartDataWithOpenPeriod = {
  ...eventsChartData,
  openPeriods: [ongoingOpenPeriod],
};

const percentChangeChartData = {
  ...eventsChartData,
  detector: MetricDetectorFixture({
    config: {detectionType: 'percent', comparisonDelta: 3600},
    conditionGroup: {
      id: '1',
      logicType: DataConditionGroupLogicType.ANY,
      conditions: [
        {
          id: '1',
          type: DataConditionType.GREATER,
          comparison: 150,
          conditionResult: DetectorPriorityLevel.HIGH,
        },
      ],
    },
  }),
  comparisonTimeseriesData: [
    {seriesName: 'count()', data: [{name: 1650571200000, value: 2}]},
  ],
};

const anomalyDetectionChartData = {
  ...eventsChartData,
  detector: MetricDetectorFixture({
    config: {detectionType: 'dynamic'},
    conditionGroup: {
      id: '1',
      logicType: DataConditionGroupLogicType.ANY,
      conditions: [
        {
          id: '1',
          type: DataConditionType.ANOMALY_DETECTION,
          comparison: {
            seasonality: 'auto',
            sensitivity: AlertRuleSensitivity.LOW,
            thresholdType: AlertRuleThresholdType.ABOVE,
          },
          conditionResult: DetectorPriorityLevel.HIGH,
        },
      ],
    },
  }),
  anomalyThresholds: [
    {external_alert_id: 1, timestamp: 1650571200, value: 3, yhat_lower: 1, yhat_upper: 6},
  ],
};

function collectFontFamilies(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.flatMap(collectFontFamilies);
  }

  if (value === null || typeof value !== 'object') {
    return [];
  }

  return Object.entries(value).flatMap(([key, nestedValue]) =>
    key === 'fontFamily' ? [String(nestedValue)] : collectFontFamilies(nestedValue)
  );
}

const eventsDataSource = SnubaQueryDataSourceFixture();

const ONE_DAY_SECONDS = 24 * 60 * 60;

const crashFreeDataSource = SnubaQueryDataSourceFixture({
  queryObj: {
    ...eventsDataSource.queryObj,
    snubaQuery: {
      ...eventsDataSource.queryObj.snubaQuery,
      aggregate: SessionsAggregate.CRASH_FREE_SESSIONS,
      dataset: Dataset.METRICS,
      timeWindow: ONE_DAY_SECONDS,
    },
  },
});

const sessionsChartData = {
  detector: MetricDetectorFixture({dataSources: [crashFreeDataSource]}),
  sessionResponse: SessionsFieldFixture(SessionFieldWithOperation.SESSIONS),
  openPeriods: [],
};

describe('makeMetricDetectorCharts', () => {
  it.each([
    ChartType.SLACK_METRIC_DETECTOR_EVENTS,
    ChartType.SLACK_METRIC_DETECTOR_SESSIONS,
  ])('draws %s at one image pixel per chart pixel', chartType => {
    const {width, height, devicePixelRatio} = findChart(chartType);

    expect({width, height, devicePixelRatio}).toEqual({width: 450, height: 150});
  });

  it.each([
    ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS,
    ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS,
  ])('draws %s at the width Slack displays with twice the image pixels', chartType => {
    const {width, height, devicePixelRatio} = findChart(chartType);

    expect({width, height, devicePixelRatio}).toEqual({
      width: 600,
      height: 200,
      devicePixelRatio: 2,
    });
  });

  it('labels the standard chart in the font every Chartcuterie release can draw', () => {
    const standardChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    expect(standardChart.getOption(eventsChartData)).toMatchObject({
      xAxis: {axisLabel: {fontFamily: 'sans-serif'}},
      yAxis: {axisLabel: {fontFamily: 'sans-serif'}},
    });
  });

  it('labels the higher resolution chart in Rubik', () => {
    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
    );

    expect(higherResolutionChart.getOption(eventsChartData)).toMatchObject({
      xAxis: {axisLabel: {fontFamily: 'Rubik'}},
      yAxis: [{axisLabel: {fontFamily: 'Rubik'}}],
    });
  });

  it('uses no font other than Rubik anywhere in the higher resolution chart', () => {
    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
    );

    const chartOption = higherResolutionChart.getOption(eventsChartDataWithOpenPeriod);

    const fontFamilies = new Set(collectFontFamilies(chartOption));

    expect(fontFamilies).toEqual(new Set(['Rubik']));
  });

  it('keeps the x-axis line color when open periods move the axis down', () => {
    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
    );

    const chartOption = higherResolutionChart.getOption(eventsChartDataWithOpenPeriod);

    expect(chartOption).toMatchObject({
      xAxis: {
        offset: expect.any(Number),
        axisLine: {onZero: false, lineStyle: {color: expect.any(String)}},
      },
    });
  });

  it('shades threshold bands in the higher resolution chart and not in the standard chart', () => {
    const standardChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
    );

    const thresholdBand = expect.objectContaining({markArea: expect.anything()});

    expect(higherResolutionChart.getOption(eventsChartData).series).toEqual(
      expect.arrayContaining([thresholdBand])
    );

    expect(standardChart.getOption(eventsChartData).series).not.toEqual(
      expect.arrayContaining([thresholdBand])
    );
  });

  it('draws percent change thresholds in the higher resolution chart and not in the standard chart', () => {
    const standardChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
    );

    const percentChangeThreshold = expect.objectContaining({
      name: '50% Higher Threshold',
    });

    expect(higherResolutionChart.getOption(percentChangeChartData).series).toEqual(
      expect.arrayContaining([percentChangeThreshold])
    );

    expect(standardChart.getOption(percentChangeChartData).series).not.toEqual(
      expect.arrayContaining([percentChangeThreshold])
    );
  });

  it('draws the latest evaluation as the last point in the higher resolution chart and not in the standard chart', () => {
    const standardChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
    );

    const seriesEndingAtLatestEvaluation = expect.objectContaining({
      data: [
        [1650571260000, 3],
        [1650571290000, 9],
      ],
    });

    expect(higherResolutionChart.getOption(latestEvaluationChartData).series).toEqual(
      expect.arrayContaining([seriesEndingAtLatestEvaluation])
    );

    expect(standardChart.getOption(latestEvaluationChartData).series).not.toEqual(
      expect.arrayContaining([seriesEndingAtLatestEvaluation])
    );
  });

  it('draws anomaly bounds in the higher resolution chart and not in the standard chart', () => {
    const standardChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS
    );

    const anomalyBound = expect.objectContaining({name: 'Upper Threshold'});

    expect(higherResolutionChart.getOption(anomalyDetectionChartData).series).toEqual(
      expect.arrayContaining([anomalyBound])
    );

    expect(standardChart.getOption(anomalyDetectionChartData).series).not.toEqual(
      expect.arrayContaining([anomalyBound])
    );
  });

  it('draws the crash free rate at the start of each bucket in the standard chart', () => {
    const standardChart = findChart(ChartType.SLACK_METRIC_DETECTOR_SESSIONS);

    const {series} = standardChart.getOption(sessionsChartData);

    expect(series).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          name: 'Crash Free Session Rate',
          data: [
            ['2021-03-17T00:00:00Z', 100],
            ['2021-03-18T00:00:00Z', 100],
          ],
        }),
      ])
    );
  });

  it('draws the crash free rate at the end of each bucket in the higher resolution chart', () => {
    const higherResolutionChart = findChart(
      ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS
    );

    const {series} = higherResolutionChart.getOption(sessionsChartData);

    expect(series).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          name: 'Crash Free Session Rate',
          data: [
            [Date.parse('2021-03-18T00:00:00Z'), 100],
            [Date.parse('2021-03-19T00:00:00Z'), 100],
          ],
        }),
      ])
    );
  });
});
