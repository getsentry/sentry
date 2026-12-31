import {ThemeFixture} from 'sentry-fixture/theme';

import {makeDiscoverCharts} from './discover';
import {ChartType} from './types';

const discoverCharts = makeDiscoverCharts(ThemeFixture());

function findChart(chartType: ChartType) {
  return discoverCharts.find(chart => chart.key === chartType)!;
}

const STANDARD_AND_HIGHER_RESOLUTION_CHART_TYPES: Array<[ChartType, ChartType]> = [
  [
    ChartType.SLACK_DISCOVER_TOTAL_PERIOD,
    ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD,
  ],
  [
    ChartType.SLACK_DISCOVER_TOTAL_DAILY,
    ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_DAILY,
  ],
  [
    ChartType.SLACK_DISCOVER_TOP5_PERIOD,
    ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD,
  ],
  [
    ChartType.SLACK_DISCOVER_TOP5_PERIOD_LINE,
    ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD_LINE,
  ],
  [
    ChartType.SLACK_DISCOVER_TOP5_DAILY,
    ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_DAILY,
  ],
  [
    ChartType.SLACK_DISCOVER_PREVIOUS_PERIOD,
    ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_PREVIOUS_PERIOD,
  ],
];

const STANDARD_CHART_TYPES = STANDARD_AND_HIGHER_RESOLUTION_CHART_TYPES.map(
  ([standardChartType]) => standardChartType
);

const HIGHER_RESOLUTION_CHART_TYPES = STANDARD_AND_HIGHER_RESOLUTION_CHART_TYPES.map(
  ([, higherResolutionChartType]) => higherResolutionChartType
);

const TOTAL_PERIOD_CHART_TYPES = [
  ChartType.SLACK_DISCOVER_TOTAL_PERIOD,
  ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD,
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
  it.each(STANDARD_CHART_TYPES)(
    'draws %s at one image pixel per chart pixel',
    chartType => {
      const {width, height, devicePixelRatio} = findChart(chartType);

      expect({width, height, devicePixelRatio}).toEqual({width: 450, height: 150});
    }
  );

  it.each(HIGHER_RESOLUTION_CHART_TYPES)(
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

  it.each(STANDARD_CHART_TYPES)(
    'labels %s in the font every Chartcuterie release can draw',
    chartType => {
      const standardChart = findChart(chartType);

      expect(standardChart.getOption(singleSeriesChartData)).toMatchObject({
        xAxis: {axisLabel: {fontFamily: 'sans-serif'}},
        yAxis: {axisLabel: {fontFamily: 'sans-serif'}},
        legend: {
          textStyle: {fontFamily: 'sans-serif'},
          pageTextStyle: {fontFamily: 'sans-serif'},
        },
      });
    }
  );

  it.each(HIGHER_RESOLUTION_CHART_TYPES)('labels %s in Rubik', chartType => {
    const higherResolutionChart = findChart(chartType);

    expect(higherResolutionChart.getOption(singleSeriesChartData)).toMatchObject({
      xAxis: {axisLabel: {fontFamily: 'Rubik'}},
      yAxis: {axisLabel: {fontFamily: 'Rubik'}},
      legend: {textStyle: {fontFamily: 'Rubik'}, pageTextStyle: {fontFamily: 'Rubik'}},
    });
  });

  it.each(HIGHER_RESOLUTION_CHART_TYPES)(
    'labels the x-axis of %s in Rubik when there are multiple series',
    chartType => {
      const higherResolutionChart = findChart(chartType);

      expect(higherResolutionChart.getOption(multipleSeriesChartData)).toMatchObject({
        xAxis: {axisLabel: {fontFamily: 'Rubik'}},
      });
    }
  );

  it.each(STANDARD_AND_HIGHER_RESOLUTION_CHART_TYPES)(
    'draws the same series in %s and %s',
    (standardChartType, higherResolutionChartType) => {
      const standardChart = findChart(standardChartType);

      const higherResolutionChart = findChart(higherResolutionChartType);

      expect(higherResolutionChart.getOption(multipleSeriesChartData).series).toEqual(
        standardChart.getOption(multipleSeriesChartData).series
      );
    }
  );

  it.each(TOTAL_PERIOD_CHART_TYPES)('shades the anomaly period in %s', chartType => {
    const totalPeriodChart = findChart(chartType);

    expect(totalPeriodChart.getOption(anomalyPeriodChartData)).toMatchObject({
      series: [
        {
          markArea: {data: [[{xAxis: 1650571260000}, {xAxis: 1650571440000}]]},
          markLine: {data: [{xAxis: 1650571260000}, {xAxis: 1650571440000}]},
        },
      ],
    });
  });

  it.each(TOTAL_PERIOD_CHART_TYPES)(
    'shades nothing in %s without an anomaly period',
    chartType => {
      const totalPeriodChart = findChart(chartType);

      const {series} = totalPeriodChart.getOption(singleSeriesChartData);

      expect(series).toEqual([
        expect.not.objectContaining({markArea: expect.anything()}),
      ]);
      expect(series).toEqual([
        expect.not.objectContaining({markLine: expect.anything()}),
      ]);
    }
  );

  it.each(TOTAL_PERIOD_CHART_TYPES)(
    'leaves room between the legend and the shading in %s',
    chartType => {
      const totalPeriodChart = findChart(chartType);

      expect(totalPeriodChart.getOption(anomalyPeriodChartData)).toMatchObject({
        grid: {top: 30},
      });
    }
  );

  it.each(TOTAL_PERIOD_CHART_TYPES)(
    'keeps the plot where it is in %s without an anomaly period',
    chartType => {
      const totalPeriodChart = findChart(chartType);

      expect(totalPeriodChart.getOption(singleSeriesChartData)).toMatchObject({
        grid: {top: 20},
      });
    }
  );
});
