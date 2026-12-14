import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {ThemeFixture} from 'sentry-fixture/theme';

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
      yAxis: {axisLabel: {fontFamily: 'Rubik'}},
    });
  });
});
