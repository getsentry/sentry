import type {Theme} from '@emotion/react';
import type {YAXisComponentOption} from 'echarts';
import merge from 'lodash/merge';

import {resolveTheme} from '@sentry/scraps/theme';

type Props = YAXisComponentOption & {theme: Theme};

export function createYAxisOptions({
  theme: themeProp,
  ...props
}: Props): YAXisComponentOption {
  const theme = resolveTheme(themeProp);
  return merge(
    {
      axisLine: {show: false},
      axisTick: {show: false},
      axisLabel: {
        color: theme.tokens.content.secondary,
        fontFamily: theme.font.family.sans,
      },
      splitLine: {lineStyle: {color: theme.colors.gray300, opacity: 0.3}},
    },
    props
  );
}
