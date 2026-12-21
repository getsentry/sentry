import type {Theme} from '@emotion/react';
import type {LineSeriesOption, XAXisComponentOption, YAXisComponentOption} from 'echarts';
import merge from 'lodash/merge';

import type {AreaChartSeries} from 'sentry/components/charts/areaChart';
import {createXAxisOptions} from 'sentry/components/charts/components/xAxis';
import {createAreaSeries} from 'sentry/components/charts/series/areaSeries';
import type {SessionApiResponse} from 'sentry/types/organization';
import {getHigherResolutionMetricDetectorChartOption} from 'sentry/views/detectors/components/details/metric/charts/higherResolutionMetricDetectorChartOptions';
import {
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

export const EVENTS_CHART_TYPES = [
  ChartType.SLACK_METRIC_DETECTOR_EVENTS,
  ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS,
];

export const SESSIONS_CHART_TYPES = [
  ChartType.SLACK_METRIC_DETECTOR_SESSIONS,
  ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS,
];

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
    getHigherResolutionMetricDetectorChartOption(data, theme);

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
    getOption: (data: MetricDetectorChartData) =>
      createMetricDetectorChartOption(data, theme),
    ...higherResolutionSlackChartSize,
  };

  const sessionsChart = {
    getOption: (data: MetricDetectorSessionData) =>
      createMetricDetectorChartOption(transformSessionData(data), theme),
    ...higherResolutionSlackChartSize,
  };

  return [
    ...EVENTS_CHART_TYPES.map(key => ({key, ...eventsChart})),
    ...SESSIONS_CHART_TYPES.map(key => ({key, ...sessionsChart})),
  ];
}
