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
  higherResolutionSlackChartSize,
  makeSlackChartDefaults,
  RUBIK_FONT_FAMILY,
} from './slack';
import type {RenderDescriptor} from './types';
import {ChartType} from './types';

const TOTAL_PERIOD_CHART_TYPES = [
  ChartType.SLACK_DISCOVER_TOTAL_PERIOD,
  ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_PERIOD,
];

const TOTAL_DAILY_CHART_TYPES = [
  ChartType.SLACK_DISCOVER_TOTAL_DAILY,
  ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOTAL_DAILY,
];

const TOP5_PERIOD_CHART_TYPES = [
  ChartType.SLACK_DISCOVER_TOP5_PERIOD,
  ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD,
];

const TOP5_PERIOD_LINE_CHART_TYPES = [
  ChartType.SLACK_DISCOVER_TOP5_PERIOD_LINE,
  ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_PERIOD_LINE,
];

const TOP5_DAILY_CHART_TYPES = [
  ChartType.SLACK_DISCOVER_TOP5_DAILY,
  ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_TOP5_DAILY,
];

const PREVIOUS_PERIOD_CHART_TYPES = [
  ChartType.SLACK_DISCOVER_PREVIOUS_PERIOD,
  ChartType.SLACK_DISCOVER_HIGHER_RESOLUTION_PREVIOUS_PERIOD,
];

export function makeDiscoverCharts(theme: Theme): Array<RenderDescriptor<ChartType>> {
  const discoverxAxis = createXAxisOptions({
    theme,
    splitNumber: 3,
    isGroupedByDate: true,
    axisLabel: {fontSize: 11, fontFamily: RUBIK_FONT_FAMILY},
  });

  const slackChartDefaults = makeSlackChartDefaults(theme, RUBIK_FONT_FAMILY);

  const totalPeriodChart = {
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
    ...higherResolutionSlackChartSize,
  };

  const totalDailyChart = {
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
    ...higherResolutionSlackChartSize,
  };

  const top5PeriodChart = {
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
    ...higherResolutionSlackChartSize,
  };

  const top5PeriodLineChart = {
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
    ...higherResolutionSlackChartSize,
  };

  const top5DailyChart = {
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
    ...higherResolutionSlackChartSize,
  };

  const previousPeriodChart = {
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
    ...higherResolutionSlackChartSize,
  };

  return [
    ...TOTAL_PERIOD_CHART_TYPES.map(key => ({key, ...totalPeriodChart})),
    ...TOTAL_DAILY_CHART_TYPES.map(key => ({key, ...totalDailyChart})),
    ...TOP5_PERIOD_CHART_TYPES.map(key => ({key, ...top5PeriodChart})),
    ...TOP5_PERIOD_LINE_CHART_TYPES.map(key => ({key, ...top5PeriodLineChart})),
    ...TOP5_DAILY_CHART_TYPES.map(key => ({key, ...top5DailyChart})),
    ...PREVIOUS_PERIOD_CHART_TYPES.map(key => ({key, ...previousPeriodChart})),
  ];
}
