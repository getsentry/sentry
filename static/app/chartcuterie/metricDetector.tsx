import type {Theme} from '@emotion/react';
import type {LineSeriesOption, YAXisComponentOption} from 'echarts';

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
  DEFAULT_FONT_FAMILY,
  higherResolutionSlackChartSize,
  makeSlackChartDefaults,
  RUBIK_FONT_FAMILY,
  slackChartSize,
} from './slack';
import type {RenderDescriptor} from './types';
import {ChartType} from './types';

interface MetricDetectorChartVariant {
  eventsChartType: ChartType;
  fontFamily: string;
  sessionsChartType: ChartType;
  size: Pick<RenderDescriptor, 'devicePixelRatio' | 'height' | 'width'>;
}

const STANDARD_VARIANT: MetricDetectorChartVariant = {
  eventsChartType: ChartType.SLACK_METRIC_DETECTOR_EVENTS,
  sessionsChartType: ChartType.SLACK_METRIC_DETECTOR_SESSIONS,
  fontFamily: DEFAULT_FONT_FAMILY,
  size: slackChartSize,
};

const HIGHER_RESOLUTION_VARIANT: MetricDetectorChartVariant = {
  eventsChartType: ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_EVENTS,
  sessionsChartType: ChartType.SLACK_METRIC_DETECTOR_HIGHER_RESOLUTION_SESSIONS,
  fontFamily: RUBIK_FONT_FAMILY,
  size: higherResolutionSlackChartSize,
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

function makeMetricDetectorChartVariant(
  theme: Theme,
  variant: MetricDetectorChartVariant
): Array<RenderDescriptor<ChartType>> {
  const slackChartDefaults = makeSlackChartDefaults(theme);
  const metricDetectorCharts: Array<RenderDescriptor<ChartType>> = [];

  const metricDetectorXaxis = createXAxisOptions({
    theme,
    splitNumber: 3,
    isGroupedByDate: true,
    axisLabel: {fontSize: 11, fontFamily: variant.fontFamily},
  });
  const metricDetectorYaxis: YAXisComponentOption = {
    axisLabel: {fontSize: 11, fontFamily: variant.fontFamily},
    splitLine: {lineStyle: {color: theme.colors.gray300, opacity: 0.3}},
  };

  metricDetectorCharts.push({
    key: variant.eventsChartType,
    getOption: (data: MetricDetectorChartData) => {
      const {chartOption} = getMetricDetectorChartOption(data, theme);

      return {
        ...chartOption,
        backgroundColor: theme.tokens.background.primary,
        series: transformAreaSeries(chartOption.series, variant.fontFamily),
        xAxis: metricDetectorXaxis,
        yAxis: {
          ...chartOption.yAxis,
          ...metricDetectorYaxis,
          axisLabel: {...chartOption.yAxis!.axisLabel, ...metricDetectorYaxis.axisLabel},
        },
        grid: slackChartDefaults.grid,
      };
    },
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
      const {chartOption} = getMetricDetectorChartOption(
        {
          ...rest,
          detector,
          timeseriesData: transformSessionResponseToSeries(sessionResponse, detector),
        },
        theme
      );

      return {
        ...chartOption,
        backgroundColor: theme.tokens.background.primary,
        series: transformAreaSeries(chartOption.series, variant.fontFamily),
        xAxis: metricDetectorXaxis,
        yAxis: {
          ...chartOption.yAxis,
          ...metricDetectorYaxis,
          axisLabel: {...chartOption.yAxis!.axisLabel, ...metricDetectorYaxis.axisLabel},
        },
        grid: slackChartDefaults.grid,
      };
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
