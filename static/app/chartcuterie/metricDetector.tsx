import type {Theme} from '@emotion/react';
import type {LineSeriesOption, XAXisComponentOption, YAXisComponentOption} from 'echarts';
import merge from 'lodash/merge';

import type {AreaChartSeries} from 'sentry/components/charts/areaChart';
import {createXAxisOptions} from 'sentry/components/charts/components/xAxis';
import {createAreaSeries} from 'sentry/components/charts/series/areaSeries';
import type {SessionApiResponse} from 'sentry/types/organization';
import {getHigherResolutionMetricDetectorChartOption} from 'sentry/views/detectors/components/details/metric/charts/higherResolutionMetricDetectorChartOptions';
import {
  getMetricDetectorChartOption,
  transformSessionResponseToSeries,
  type MetricDetectorChartData,
} from 'sentry/views/detectors/components/details/metric/charts/metricDetectorChartOptions';

import {
  DEFAULT_FONT_FAMILY,
  higherResolutionSlackChartSize,
  makeSlackChartDefaults,
  RUBIK_FONT_FAMILY,
  slackChartSize,
} from './slack';
import type {RenderDescriptor, RenderOption} from './types';
import {ChartType} from './types';

interface MetricDetectorChartVariant {
  createChartOption: (data: MetricDetectorChartData, theme: Theme) => RenderOption;
  eventsChartType: ChartType;
  sessionsChartType: ChartType;
  size: Pick<RenderDescriptor, 'devicePixelRatio' | 'height' | 'width'>;
}

const STANDARD_VARIANT: MetricDetectorChartVariant = {
  eventsChartType: ChartType.SLACK_METRIC_DETECTOR_EVENTS,
  sessionsChartType: ChartType.SLACK_METRIC_DETECTOR_SESSIONS,
  size: slackChartSize,
  createChartOption: createStandardChartOption,
};

const HIGHER_RESOLUTION_VARIANT: MetricDetectorChartVariant = {
  eventsChartType: ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS,
  sessionsChartType: ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS,
  size: higherResolutionSlackChartSize,
  createChartOption: createHigherResolutionChartOption,
};

function transformAreaSeries(
  series: AreaChartSeries[],
  fontFamily: string
): LineSeriesOption[] {
  return series.map(({seriesName, data, ...otherSeriesProps}) => {
    const areaSeries = createAreaSeries({
      name: seriesName,
      data: data.map(({name, value}) => [name, value]),
      lineStyle: {opacity: 1, width: 0.4},
      areaStyle: {opacity: 1},
      animation: false,
      animationThreshold: 1,
      animationDuration: 0,
      ...otherSeriesProps,
    });

    // The incident label does not pick up the font family of the axis labels
    if (areaSeries.markLine?.label) {
      areaSeries.markLine.label.fontFamily = fontFamily;
    }

    return areaSeries;
  });
}

function createMetricDetectorXAxis(
  theme: Theme,
  fontFamily: string
): XAXisComponentOption {
  return createXAxisOptions({
    theme,
    splitNumber: 3,
    isGroupedByDate: true,
    axisLabel: {fontSize: 11, fontFamily},
  });
}

function createMetricDetectorYAxis(
  theme: Theme,
  fontFamily: string
): YAXisComponentOption {
  return {
    axisLabel: {fontSize: 11, fontFamily},
    splitLine: {lineStyle: {color: theme.colors.gray300, opacity: 0.3}},
  };
}

function createStandardChartOption(
  data: MetricDetectorChartData,
  theme: Theme
): RenderOption {
  const {chartOption} = getMetricDetectorChartOption(data, theme);

  const metricDetectorYaxis = createMetricDetectorYAxis(theme, DEFAULT_FONT_FAMILY);

  return {
    ...chartOption,
    backgroundColor: theme.tokens.background.primary,
    series: transformAreaSeries(chartOption.series, DEFAULT_FONT_FAMILY),
    xAxis: createMetricDetectorXAxis(theme, DEFAULT_FONT_FAMILY),
    yAxis: {
      ...chartOption.yAxis,
      ...metricDetectorYaxis,
      axisLabel: {...chartOption.yAxis!.axisLabel, ...metricDetectorYaxis.axisLabel},
    },
    grid: makeSlackChartDefaults(theme).grid,
  };
}

function createHigherResolutionChartOption(
  data: MetricDetectorChartData,
  theme: Theme
): RenderOption {
  const {series, additionalSeries, yAxis, additionalYAxes, xAxis, grid} =
    getHigherResolutionMetricDetectorChartOption(data, theme);

  const metricDetectorYaxis = createMetricDetectorYAxis(theme, RUBIK_FONT_FAMILY);

  return {
    backgroundColor: theme.tokens.background.primary,
    series: [...transformAreaSeries(series, RUBIK_FONT_FAMILY), ...additionalSeries],
    xAxis: merge(createMetricDetectorXAxis(theme, RUBIK_FONT_FAMILY), xAxis),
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

function makeMetricDetectorChartVariant(
  theme: Theme,
  variant: MetricDetectorChartVariant
): Array<RenderDescriptor<ChartType>> {
  const metricDetectorCharts: Array<RenderDescriptor<ChartType>> = [];

  metricDetectorCharts.push({
    key: variant.eventsChartType,
    getOption: (data: MetricDetectorChartData) => variant.createChartOption(data, theme),
    ...variant.size,
  });

  interface MetricDetectorSessionData extends Omit<
    MetricDetectorChartData,
    'timeseriesData'
  > {
    sessionResponse: SessionApiResponse;
  }

  metricDetectorCharts.push({
    key: variant.sessionsChartType,
    getOption: (data: MetricDetectorSessionData) => {
      const {sessionResponse, detector, ...rest} = data;

      return variant.createChartOption(
        {
          ...rest,
          detector,
          timeseriesData: transformSessionResponseToSeries(sessionResponse, detector),
        },
        theme
      );
    },
    ...variant.size,
  });

  return metricDetectorCharts;
}

export function makeMetricDetectorCharts(
  theme: Theme
): Array<RenderDescriptor<ChartType>> {
  const metricDetectorChartVariants: MetricDetectorChartVariant[] = [
    STANDARD_VARIANT,
    HIGHER_RESOLUTION_VARIANT,
  ];

  return metricDetectorChartVariants.flatMap(variant =>
    makeMetricDetectorChartVariant(theme, variant)
  );
}
