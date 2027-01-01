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

import {
  EVENTS_CHART_TYPES,
  makeMetricDetectorCharts,
  SESSIONS_CHART_TYPES,
} from './metricDetector';
import type {ChartType} from './types';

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
  it.each([...EVENTS_CHART_TYPES, ...SESSIONS_CHART_TYPES])(
    'draws %s at the width Slack displays with twice the image pixels',
    chartType => {
      const {width, height, devicePixelRatio} = findChart(chartType);

      expect({width, height, devicePixelRatio}).toEqual({
        width: 600,
        height: 200,
        devicePixelRatio: 2,
      });
    }
  );

  it.each(EVENTS_CHART_TYPES)('labels %s in Rubik', chartType => {
    const chart = findChart(chartType);

    expect(chart.getOption(eventsChartData)).toMatchObject({
      xAxis: {axisLabel: {fontFamily: 'Rubik'}},
      yAxis: [{axisLabel: {fontFamily: 'Rubik'}}],
    });
  });

  it.each(EVENTS_CHART_TYPES)(
    'uses no font other than Rubik anywhere in %s',
    chartType => {
      const chart = findChart(chartType);

      const chartOption = chart.getOption(eventsChartDataWithOpenPeriod);

      const fontFamilies = new Set(collectFontFamilies(chartOption));

      expect(fontFamilies).toEqual(new Set(['Rubik']));
    }
  );

  it.each(EVENTS_CHART_TYPES)(
    'keeps the x-axis line color when open periods move the axis down in %s',
    chartType => {
      const chart = findChart(chartType);

      const chartOption = chart.getOption(eventsChartDataWithOpenPeriod);

      expect(chartOption).toMatchObject({
        xAxis: {
          offset: expect.any(Number),
          axisLine: {onZero: false, lineStyle: {color: expect.any(String)}},
        },
      });
    }
  );

  it.each(EVENTS_CHART_TYPES)('shades threshold bands in %s', chartType => {
    const chart = findChart(chartType);

    const thresholdBand = expect.objectContaining({markArea: expect.anything()});

    expect(chart.getOption(eventsChartData).series).toEqual(
      expect.arrayContaining([thresholdBand])
    );
  });

  it.each(EVENTS_CHART_TYPES)('draws percent change thresholds in %s', chartType => {
    const chart = findChart(chartType);

    const percentChangeThreshold = expect.objectContaining({
      name: '50% Higher Threshold',
    });

    expect(chart.getOption(percentChangeChartData).series).toEqual(
      expect.arrayContaining([percentChangeThreshold])
    );
  });

  it.each(EVENTS_CHART_TYPES)('draws anomaly bounds in %s', chartType => {
    const chart = findChart(chartType);

    const anomalyBound = expect.objectContaining({name: 'Upper Threshold'});

    expect(chart.getOption(anomalyDetectionChartData).series).toEqual(
      expect.arrayContaining([anomalyBound])
    );
  });

  it.each(SESSIONS_CHART_TYPES)(
    'draws the crash free rate at the end of each bucket in %s',
    chartType => {
      const chart = findChart(chartType);

      const {series} = chart.getOption(sessionsChartData);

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
    }
  );
});
