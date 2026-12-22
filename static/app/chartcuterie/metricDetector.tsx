import type {Theme} from '@emotion/react';
import type {LineSeriesOption, XAXisComponentOption, YAXisComponentOption} from 'echarts';
import merge from 'lodash/merge';

import type {AreaChartSeries} from 'sentry/components/charts/areaChart';
import {createXAxisOptions} from 'sentry/components/charts/components/xAxis';
import {createAreaSeries} from 'sentry/components/charts/series/areaSeries';
import type {SessionApiResponse} from 'sentry/types/organization';
import {
  getMetricDetectorChartOption,
  transformSessionResponseToSeries,
  type MetricDetectorChartData,
} from 'sentry/views/detectors/components/details/metric/charts/metricDetectorChartOptions';

import {
  higherResolutionSlackChartSize,
  makeSlackChartDefaults,
  RUBIK_FONT_FAMILY,
} from './slack';
import type {RenderDescriptor, RenderOption} from './types';
import {ChartType} from './types';

interface MetricDetectorSessionData extends Omit<
  MetricDetectorChartData,
  'timeseriesData'
> {
  sessionResponse: SessionApiResponse;
}

function transformAreaSeries(series: AreaChartSeries[]): LineSeriesOption[] {
  return series.map(({seriesName, data, ...otherSeriesProps}) =>
    createAreaSeries({
      name: seriesName,
      data: data.map(({name, value}) => [name, value]),
      lineStyle: {opacity: 1, width: 0.4},
      areaStyle: {opacity: 1},
      animation: false,
      animationThreshold: 1,
      animationDuration: 0,
      ...otherSeriesProps,
    })
  );
}

function createMetricDetectorXAxis(theme: Theme): XAXisComponentOption {
  return createXAxisOptions({
    theme,
    splitNumber: 3,
    isGroupedByDate: true,
    axisLabel: {fontSize: 11, fontFamily: RUBIK_FONT_FAMILY},
  });
}

function createMetricDetectorYAxis(theme: Theme): YAXisComponentOption {
  return {
    axisLabel: {fontSize: 11, fontFamily: RUBIK_FONT_FAMILY},
    splitLine: {lineStyle: {color: theme.colors.gray300, opacity: 0.3}},
  };
}

function createMetricDetectorChartOption(
  data: MetricDetectorChartData,
  theme: Theme
): RenderOption {
  const {series, additionalSeries, yAxis, additionalYAxes, xAxis, grid} =
    getMetricDetectorChartOption(data, theme);

  const metricDetectorYaxis = createMetricDetectorYAxis(theme);

  return {
    backgroundColor: theme.tokens.background.primary,
    series: [...transformAreaSeries(series), ...additionalSeries],
    xAxis: merge(createMetricDetectorXAxis(theme), xAxis),
    yAxis: [
      {
        ...yAxis,
        ...metricDetectorYaxis,
        axisLabel: {...yAxis.axisLabel, ...metricDetectorYaxis.axisLabel},
      },
      ...additionalYAxes,
    ],
    grid: {...makeSlackChartDefaults(theme).grid, ...grid},
  };
}

function transformSessionData({
  sessionResponse,
  ...chartData
}: MetricDetectorSessionData): MetricDetectorChartData {
  return {
    ...chartData,
    timeseriesData: transformSessionResponseToSeries(sessionResponse, chartData.detector),
  };
}

export function makeMetricDetectorCharts(
  theme: Theme
): Array<RenderDescriptor<ChartType>> {
  const eventsChart = {
    key: ChartType.SLACK_METRIC_DETECTOR_EVENTS,
    getOption: (data: MetricDetectorChartData) =>
      createMetricDetectorChartOption(data, theme),
    ...higherResolutionSlackChartSize,
  };

  const sessionsChart = {
    key: ChartType.SLACK_METRIC_DETECTOR_SESSIONS,
    getOption: (data: MetricDetectorSessionData) =>
      createMetricDetectorChartOption(transformSessionData(data), theme),
    ...higherResolutionSlackChartSize,
  };

  return [eventsChart, sessionsChart];
}
