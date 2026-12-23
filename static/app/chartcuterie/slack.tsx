import type {Theme} from '@emotion/react';

import {createGridOptions} from 'sentry/components/charts/components/grid';
import {legend} from 'sentry/components/charts/components/legend';
import {createXAxisOptions} from 'sentry/components/charts/components/xAxis';
import {createYAxisOptions} from 'sentry/components/charts/components/yAxis';

export const DEFAULT_FONT_FAMILY = 'sans-serif';

export const RUBIK_FONT_FAMILY = 'Rubik';

/**
 * Size configuration for SLACK_* type charts
 */
export const slackChartSize = {height: 150, width: 450};

/**
 * Slack displays an image at most 600 points wide
 * By setting the devicePixelRatio to 2, the generated image will be 1200 x 400 and then scaled down
 * This ensures the image stays sharp
 */
export const higherResolutionSlackChartSize = {
  height: 200,
  width: 600,
  devicePixelRatio: 2,
};

/**
 * Default echarts option config for slack charts
 */
export const makeSlackChartDefaults = (
  theme: Theme,
  fontFamily: string = DEFAULT_FONT_FAMILY
) => ({
  grid: createGridOptions({left: 5, right: 5, bottom: 5}),
  backgroundColor: theme.tokens.background.primary,
  legend: legend({
    theme,
    itemHeight: 6,
    top: 2,
    right: 10,
    textStyle: {fontFamily},
    pageTextStyle: {fontFamily},
  }),
  yAxis: createYAxisOptions({
    theme,
    splitNumber: 3,
    axisLabel: {fontSize: 11, fontFamily},
  }),
  xAxis: createXAxisOptions({
    theme,
    nameGap: 5,
    isGroupedByDate: true,
    axisLabel: {fontSize: 11, fontFamily},
  }),
});
