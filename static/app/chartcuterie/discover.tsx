import type {Theme} from '@emotion/react';
import type {SeriesOption} from 'echarts';

import {createXAxisOptions} from 'sentry/components/charts/components/xAxis';
import {createAreaSeries} from 'sentry/components/charts/series/areaSeries';
import {createBarSeries} from 'sentry/components/charts/series/barSeries';
import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {lightenHexToRgb} from 'sentry/components/charts/utils';
import {t} from 'sentry/locale';
import type {EventsStats} from 'sentry/types/organization';

import type {AnomalyPeriod} from './anomalyPeriod';
import {makeAnomalyPeriodGrid, makeAnomalyPeriodMarkers} from './anomalyPeriod';
import {
  DEFAULT_FONT_FAMILY,
  higherResolutionSlackChartSize,
  makeSlackChartDefaults,
  RUBIK_FONT_FAMILY,
  slackChartSize,
} from './slack';
import type {RenderDescriptor} from './types';
import {ChartType} from './types';

interface DiscoverChartVariant {
  fontFamily: string;
  previousPeriodChartType: ChartType;
  size: Pick<RenderDescriptor, 'devicePixelRatio' | 'height' | 'width'>;
  top5DailyChartType: ChartType;
  top5PeriodChartType: ChartType;
  top5PeriodLineChartType: ChartType;
  totalDailyChartType: ChartType;
  totalPeriodChartType: ChartType;
}

const STANDARD_VARIANT: DiscoverChartVariant = {
  totalPeriodChartType: ChartType.SLACK_DISCOVER_TOTAL_PERIOD,
  totalDailyChartType: ChartType.SLACK_DISCOVER_TOTAL_DAILY,
  top5PeriodChartType: ChartType.SLACK_DISCOVER_TOP5_PERIOD,
  top5PeriodLineChartType: ChartType.SLACK_DISCOVER_TOP5_PERIOD_LINE,
  top5DailyChartType: ChartType.SLACK_DISCOVER_TOP5_DAILY,
  previousPeriodChartType: ChartType.SLACK_DISCOVER_PREVIOUS_PERIOD,
  fontFamily: DEFAULT_FONT_FAMILY,
  size: slackChartSize,
};

const HIGHER_RESOLUTION_VARIANT: DiscoverChartVariant = {
  totalPeriodChartType: ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD,
  totalDailyChartType: ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_DAILY,
  top5PeriodChartType: ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD,
  top5PeriodLineChartType: ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD_LINE,
  top5DailyChartType: ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_DAILY,
  previousPeriodChartType: ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_PREVIOUS_PERIOD,
  fontFamily: RUBIK_FONT_FAMILY,
  size: higherResolutionSlackChartSize,
};

function makeDiscoverChartVariant(
  theme: Theme,
  variant: DiscoverChartVariant
): Array<RenderDescriptor<ChartType>> {
  const discoverxAxis = createXAxisOptions({
    theme,
    splitNumber: 3,
    isGroupedByDate: true,
    axisLabel: {fontSize: 11, fontFamily: variant.fontFamily},
  });

  const slackChartDefaults = makeSlackChartDefaults(theme, variant.fontFamily);
  const discoverCharts: Array<RenderDescriptor<ChartType>> = [];

  discoverCharts.push({
    key: variant.totalPeriodChartType,
    getOption: (
      data:
        | {seriesName: string; stats: EventsStats; anomalyPeriod?: AnomalyPeriod}
        | {
            stats: Record<string, EventsStats>;
            anomalyPeriod?: undefined;
            seriesName?: string;
          }
    ) => {
      if (Array.isArray(data.stats.data)) {
        const color = theme.chart.getColorPalette(data.stats.data.length - 1);
        const anomalyPeriodMarkers = data.anomalyPeriod
          ? makeAnomalyPeriodMarkers(
              data.anomalyPeriod,
              theme.tokens.dataviz.semantic.bad
            )
          : {};
        const areaSeries = createAreaSeries({
          name: data.seriesName,
          data: data.stats.data.map(([timestamp, countsForTimestamp]) => [
            timestamp * 1000,
            countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
          ]),
          lineStyle: {color: color?.[0], opacity: 1, width: 0.4},
          areaStyle: {color: color?.[0], opacity: 1},
          ...anomalyPeriodMarkers,
        });

        const grid = data.anomalyPeriod
          ? makeAnomalyPeriodGrid(slackChartDefaults.grid)
          : slackChartDefaults.grid;

        return {...slackChartDefaults, grid, useUTC: true, color, series: [areaSeries]};
      }

      const stats = Object.keys(data.stats).map(key =>
        Object.assign({}, {key}, (data.stats as any)[key])
      );
      const color = theme.chart.getColorPalette(stats.length - 1);

      const series = stats
        .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
        .map((s, i) =>
          createAreaSeries({
            name: s.key,
            stack: 'area',
            data: s.data.map(
              ([timestamp, countsForTimestamp]: [number, Array<{count: number}>]) => [
                timestamp * 1000,
                countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
              ]
            ),
            lineStyle: {color: color?.[i], opacity: 1, width: 0.4},
            areaStyle: {color: color?.[i], opacity: 1},
          })
        );

      return {...slackChartDefaults, xAxis: discoverxAxis, useUTC: true, color, series};
    },
    ...variant.size,
  });

  discoverCharts.push({
    key: variant.totalDailyChartType,
    getOption: (
      data:
        | {seriesName: string; stats: EventsStats}
        | {stats: Record<string, EventsStats>; seriesName?: string}
    ) => {
      if (Array.isArray(data.stats.data)) {
        const color = theme.chart.getColorPalette(data.stats.data.length - 1);

        const barSeries = createBarSeries({
          name: data.seriesName,
          data: data.stats.data.map(([timestamp, countsForTimestamp]) => ({
            value: [
              timestamp * 1000,
              countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
            ],
          })),
          itemStyle: {color: color?.[0], opacity: 1},
        });

        return {
          ...slackChartDefaults,
          xAxis: discoverxAxis,
          useUTC: true,
          color,
          series: [barSeries],
        };
      }

      const stats = Object.keys(data.stats).map(key =>
        Object.assign({}, {key}, (data.stats as any)[key])
      );
      const color = theme.chart.getColorPalette(stats.length - 1);

      const series = stats
        .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
        .map((s, i) =>
          createBarSeries({
            name: s.key,
            stack: 'area',
            data: s.data.map(
              ([timestamp, countsForTimestamp]: [number, Array<{count: number}>]) => ({
                value: [
                  timestamp * 1000,
                  countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
                ],
              })
            ),
            itemStyle: {color: color?.[i], opacity: 1},
          })
        );

      return {...slackChartDefaults, xAxis: discoverxAxis, useUTC: true, color, series};
    },
    ...variant.size,
  });

  discoverCharts.push({
    key: variant.top5PeriodChartType,
    getOption: (
      data:
        | {stats: Record<string, EventsStats>}
        | {stats: EventsStats; seriesName?: string}
    ) => {
      if (Array.isArray(data.stats.data)) {
        const color = theme.chart.getColorPalette(data.stats.data.length - 1);

        const areaSeries = createAreaSeries({
          data: data.stats.data.map(([timestamp, countsForTimestamp]) => [
            timestamp * 1000,
            countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
          ]),
          lineStyle: {color: color?.[0], opacity: 1, width: 0.4},
          areaStyle: {color: color?.[0], opacity: 1},
        });

        return {...slackChartDefaults, useUTC: true, color, series: [areaSeries]};
      }

      const stats = Object.values(data.stats);
      const hasOther = Object.keys(data.stats).includes('Other');
      const color = theme.chart
        .getColorPalette(stats.length - 1 - (hasOther ? 1 : 0))
        ?.slice() as string[];

      if (hasOther) {
        color.push(theme.tokens.content.secondary);
      }

      const series = stats
        .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
        .map((topSeries, i) =>
          createAreaSeries({
            stack: 'area',
            data: topSeries.data.map(
              ([timestamp, countsForTimestamp]: [number, Array<{count: number}>]) => [
                timestamp * 1000,
                countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
              ]
            ),
            lineStyle: {color: color?.[i], opacity: 1, width: 0.4},
            areaStyle: {color: color?.[i], opacity: 1},
          })
        );

      return {...slackChartDefaults, xAxis: discoverxAxis, useUTC: true, color, series};
    },
    ...variant.size,
  });

  discoverCharts.push({
    key: variant.top5PeriodLineChartType,
    getOption: (
      data:
        | {stats: Record<string, EventsStats>}
        | {stats: EventsStats; seriesName?: string}
    ) => {
      if (Array.isArray(data.stats.data)) {
        const color = theme.chart.getColorPalette(data.stats.data.length - 1);

        const lineSeries = createLineSeries({
          data: data.stats.data.map(([timestamp, countsForTimestamp]) => [
            timestamp * 1000,
            countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
          ]),
          lineStyle: {color: color?.[0], opacity: 1},
          itemStyle: {color: color?.[0]},
        });

        return {...slackChartDefaults, useUTC: true, color, series: [lineSeries]};
      }

      const stats = Object.values(data.stats);
      const hasOther = Object.keys(data.stats).includes('Other');
      const color = theme.chart
        .getColorPalette(stats.length - 1 - (hasOther ? 1 : 0))
        ?.slice() as string[];
      if (hasOther) {
        color.push(theme.tokens.content.secondary);
      }

      const series = stats
        .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
        .map((topSeries, i) =>
          createLineSeries({
            data: topSeries.data.map(
              ([timestamp, countsForTimestamp]: [number, Array<{count: number}>]) => [
                timestamp * 1000,
                countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
              ]
            ),
            lineStyle: {color: color?.[i], opacity: 1},
            itemStyle: {color: color?.[i]},
          })
        );

      return {...slackChartDefaults, xAxis: discoverxAxis, useUTC: true, color, series};
    },
    ...variant.size,
  });

  discoverCharts.push({
    key: variant.top5DailyChartType,
    getOption: (
      data:
        | {stats: Record<string, EventsStats>}
        | {stats: EventsStats; seriesName?: string}
    ) => {
      if (Array.isArray(data.stats.data)) {
        const color = theme.chart.getColorPalette(data.stats.data.length - 1);

        const areaSeries = createAreaSeries({
          data: data.stats.data.map(([timestamp, countsForTimestamp]) => [
            timestamp * 1000,
            countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
          ]),
          lineStyle: {color: color?.[0], opacity: 1, width: 0.4},
          areaStyle: {color: color?.[0], opacity: 1},
        });

        return {...slackChartDefaults, useUTC: true, color, series: [areaSeries]};
      }

      const stats = Object.values(data.stats);
      const hasOther = Object.keys(data.stats).includes('Other');
      const color = theme.chart
        .getColorPalette(stats.length - 1 - (hasOther ? 1 : 0))
        ?.slice() as string[] | undefined;
      if (hasOther) {
        color?.push(theme.tokens.content.secondary);
      }

      const series = stats
        .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
        .map((topSeries, i) =>
          createBarSeries({
            stack: 'area',
            data: topSeries.data.map(
              ([timestamp, countsForTimestamp]: [number, Array<{count: number}>]) => [
                timestamp * 1000,
                countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
              ]
            ),
            itemStyle: {color: color?.[i], opacity: 1},
          })
        );

      return {...slackChartDefaults, xAxis: discoverxAxis, useUTC: true, color, series};
    },
    ...variant.size,
  });

  discoverCharts.push({
    key: variant.previousPeriodChartType,
    getOption: (
      data:
        | {seriesName: string; stats: EventsStats}
        | {stats: Record<string, EventsStats>; seriesName?: string}
    ) => {
      if (Array.isArray(data.stats.data)) {
        const dataMiddleIndex = Math.floor(data.stats.data.length / 2);
        const current = data.stats.data.slice(dataMiddleIndex);
        const previous = data.stats.data.slice(0, dataMiddleIndex);
        const color = theme.chart.getColorPalette(data.stats.data.length - 1);
        const areaSeries = createAreaSeries({
          name: data.seriesName,
          data: current.map(([timestamp, countsForTimestamp]) => [
            timestamp * 1000,
            countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
          ]),
          lineStyle: {color: color?.[0], opacity: 1, width: 0.4},
          areaStyle: {color: color?.[0], opacity: 1},
        });

        const previousPeriod = createLineSeries({
          name: t('previous %s', data.seriesName),
          data: previous.map(([_, countsForTimestamp], i) => [
            current[i]![0] * 1000,
            countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
          ]),
          lineStyle: {color: theme.colors.gray200, type: 'dotted'},
          itemStyle: {color: theme.colors.gray200},
        });

        return {
          ...slackChartDefaults,
          useUTC: true,
          color,
          series: [areaSeries, previousPeriod],
        };
      }

      const stats = Object.keys(data.stats).map(key =>
        Object.assign({}, {key}, (data.stats as any)[key])
      );
      const color = theme.chart.getColorPalette(stats.length - 1) ?? [];
      const previousPeriodColor = lightenHexToRgb(color);

      const areaSeries: SeriesOption[] = [];
      const lineSeries: SeriesOption[] = [];

      stats
        .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
        .forEach((s, i) => {
          const dataMiddleIndex = Math.floor(s.data.length / 2);
          const current = s.data.slice(dataMiddleIndex);
          const previous = s.data.slice(0, dataMiddleIndex);
          areaSeries.push(
            createAreaSeries({
              name: s.key,
              stack: 'area',
              data: s.data
                .slice(dataMiddleIndex)
                .map(
                  ([timestamp, countsForTimestamp]: [number, Array<{count: number}>]) => [
                    timestamp * 1000,
                    countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
                  ]
                ),
              lineStyle: {color: color?.[i], opacity: 1, width: 0.4},
              areaStyle: {color: color?.[i], opacity: 1},
            })
          );
          lineSeries.push(
            createLineSeries({
              name: t('previous %s', s.key),
              stack: 'previous',
              data: previous.map(
                (
                  [_, countsForTimestamp]: [number, Array<{count: number}>],
                  index: number
                ) => [
                  current[index][0] * 1000,
                  countsForTimestamp.reduce((acc, {count}) => acc + count, 0),
                ]
              ),
              lineStyle: {color: previousPeriodColor?.[i], type: 'dotted'},
              itemStyle: {color: previousPeriodColor?.[i]},
            })
          );
        });

      return {
        ...slackChartDefaults,
        xAxis: discoverxAxis,
        useUTC: true,
        color,
        series: [...areaSeries, ...lineSeries],
      };
    },
    ...variant.size,
  });

  return discoverCharts;
}

export function makeDiscoverCharts(theme: Theme): Array<RenderDescriptor<ChartType>> {
  const discoverChartVariants: DiscoverChartVariant[] = [
    STANDARD_VARIANT,
    HIGHER_RESOLUTION_VARIANT,
  ];

  return discoverChartVariants.flatMap(variant =>
    makeDiscoverChartVariant(theme, variant)
  );
}
