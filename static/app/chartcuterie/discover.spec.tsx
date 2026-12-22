import {ThemeFixture} from 'sentry-fixture/theme';

import {makeDiscoverCharts} from './discover';
import {ChartType} from './types';

const discoverCharts = makeDiscoverCharts(ThemeFixture());

function findChart(chartType: ChartType) {
  return discoverCharts.find(chart => chart.key === chartType)!;
}

const CHART_TYPES = [
  ChartType.SLACK_DISCOVER_TOTAL_PERIOD,
  ChartType.SLACK_DISCOVER_TOTAL_DAILY,
  ChartType.SLACK_DISCOVER_TOP5_PERIOD,
  ChartType.SLACK_DISCOVER_TOP5_PERIOD_LINE,
  ChartType.SLACK_DISCOVER_TOP5_DAILY,
  ChartType.SLACK_DISCOVER_PREVIOUS_PERIOD,
];

const singleSeriesChartData = {
  seriesName: 'count()',
  stats: {
    data: [
      [1650571200, [{count: 3}]],
      [1650571500, [{count: 5}]],
    ],
  },
};

const anomalyPeriodChartData = {
  ...singleSeriesChartData,
  anomalyPeriod: {start: 1650571260, end: 1650571440},
};

const multipleSeriesChartData = {
  stats: {
    'count()': {
      order: 0,
      data: [
        [1650571200, [{count: 3}]],
        [1650571500, [{count: 5}]],
      ],
    },
    'count_unique(user)': {
      order: 1,
      data: [
        [1650571200, [{count: 1}]],
        [1650571500, [{count: 2}]],
      ],
    },
  },
};

describe('makeDiscoverCharts', () => {
  it.each(CHART_TYPES)(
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

  it.each(CHART_TYPES)('labels %s in Rubik', chartType => {
    const chart = findChart(chartType);

    expect(chart.getOption(singleSeriesChartData)).toMatchObject({
      xAxis: {axisLabel: {fontFamily: 'Rubik'}},
      yAxis: {axisLabel: {fontFamily: 'Rubik'}},
      legend: {textStyle: {fontFamily: 'Rubik'}, pageTextStyle: {fontFamily: 'Rubik'}},
    });
  });

  it.each(CHART_TYPES)(
    'labels the x-axis of %s in Rubik when there are multiple series',
    chartType => {
      const chart = findChart(chartType);

      expect(chart.getOption(multipleSeriesChartData)).toMatchObject({
        xAxis: {axisLabel: {fontFamily: 'Rubik'}},
      });
    }
  );

  it('shades the anomaly period in the total period chart', () => {
    const totalPeriodChart = findChart(ChartType.SLACK_DISCOVER_TOTAL_PERIOD);

    expect(totalPeriodChart.getOption(anomalyPeriodChartData)).toMatchObject({
      series: [
        {
          markArea: {data: [[{xAxis: 1650571260000}, {xAxis: 1650571440000}]]},
          markLine: {data: [{xAxis: 1650571260000}, {xAxis: 1650571440000}]},
        },
      ],
    });
  });

  it('shades nothing in the total period chart without an anomaly period', () => {
    const totalPeriodChart = findChart(ChartType.SLACK_DISCOVER_TOTAL_PERIOD);

    const {series} = totalPeriodChart.getOption(singleSeriesChartData);

    expect(series).toEqual([expect.not.objectContaining({markArea: expect.anything()})]);
    expect(series).toEqual([expect.not.objectContaining({markLine: expect.anything()})]);
  });

  it('leaves room between the legend and the shading in the total period chart', () => {
    const totalPeriodChart = findChart(ChartType.SLACK_DISCOVER_TOTAL_PERIOD);

    expect(totalPeriodChart.getOption(anomalyPeriodChartData)).toMatchObject({
      grid: {top: 30},
    });
  });

  it('keeps the plot of the total period chart where it is without an anomaly period', () => {
    const totalPeriodChart = findChart(ChartType.SLACK_DISCOVER_TOTAL_PERIOD);

    expect(totalPeriodChart.getOption(singleSeriesChartData)).toMatchObject({
      grid: {top: 20},
    });
  });
});
