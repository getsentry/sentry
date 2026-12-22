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
  ])('draws %s at the width Slack displays with twice the image pixels', chartType => {
    const {width, height, devicePixelRatio} = findChart(chartType);

    expect({width, height, devicePixelRatio}).toEqual({
      width: 600,
      height: 200,
      devicePixelRatio: 2,
    });
  });

  it('labels the events chart in Rubik', () => {
    const eventsChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    expect(eventsChart.getOption(eventsChartData)).toMatchObject({
      xAxis: {axisLabel: {fontFamily: 'Rubik'}},
      yAxis: [{axisLabel: {fontFamily: 'Rubik'}}],
    });
  });

  it('uses no font other than Rubik anywhere in the events chart', () => {
    const eventsChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const chartOption = eventsChart.getOption(eventsChartDataWithOpenPeriod);

    const fontFamilies = new Set(collectFontFamilies(chartOption));

    expect(fontFamilies).toEqual(new Set(['Rubik']));
  });

  it('keeps the x-axis line color when open periods move the axis down', () => {
    const eventsChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const chartOption = eventsChart.getOption(eventsChartDataWithOpenPeriod);

    expect(chartOption).toMatchObject({
      xAxis: {
        offset: expect.any(Number),
        axisLine: {onZero: false, lineStyle: {color: expect.any(String)}},
      },
    });
  });

  it('shades threshold bands in the events chart', () => {
    const eventsChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const thresholdBand = expect.objectContaining({markArea: expect.anything()});

    expect(eventsChart.getOption(eventsChartData).series).toEqual(
      expect.arrayContaining([thresholdBand])
    );
  });

  it('draws percent change thresholds in the events chart', () => {
    const eventsChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const percentChangeThreshold = expect.objectContaining({
      name: '50% Higher Threshold',
    });

    expect(eventsChart.getOption(percentChangeChartData).series).toEqual(
      expect.arrayContaining([percentChangeThreshold])
    );
  });

  it('draws anomaly bounds in the events chart', () => {
    const eventsChart = findChart(ChartType.SLACK_METRIC_DETECTOR_EVENTS);

    const anomalyBound = expect.objectContaining({name: 'Upper Threshold'});

    expect(eventsChart.getOption(anomalyDetectionChartData).series).toEqual(
      expect.arrayContaining([anomalyBound])
    );
  });

  it('draws the crash free rate at the end of each bucket in the sessions chart', () => {
    const sessionsChart = findChart(ChartType.SLACK_METRIC_DETECTOR_SESSIONS);

    const {series} = sessionsChart.getOption(sessionsChartData);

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
