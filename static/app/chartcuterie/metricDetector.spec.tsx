import {
  MetricDetectorFixture,
  SnubaQueryDataSourceFixture,
} from 'sentry-fixture/detectors';
import {SessionsFieldFixture} from 'sentry-fixture/sessions';
import {ThemeFixture} from 'sentry-fixture/theme';

import {SessionFieldWithOperation} from 'sentry/types/organization';
import {Dataset, SessionsAggregate} from 'sentry/views/alerts/rules/metric/types';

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

const eventsDataSource = SnubaQueryDataSourceFixture();

const crashFreeDataSource = SnubaQueryDataSourceFixture({
  queryObj: {
    ...eventsDataSource.queryObj,
    snubaQuery: {
      ...eventsDataSource.queryObj.snubaQuery,
      aggregate: SessionsAggregate.CRASH_FREE_SESSIONS,
      dataset: Dataset.METRICS,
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

  it.each([
    ChartType.SLACK_METRIC_DETECTOR_SESSIONS,
    ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS,
  ])('draws the crash free rate from the session response for %s', chartType => {
    const {series} = findChart(chartType).getOption(sessionsChartData);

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
});
