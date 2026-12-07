import type {Theme} from '@emotion/react';

import type {AnnotationCategory} from 'sentry/components/charts/annotations/types';

export type AnnotationCategoryColors = Record<AnnotationCategory, string>;

/**
 * Gives each category a fixed color from the full categorical palette, so a
 * category looks the same in the chart and the list whatever else is shown.
 * Skips the palette's darkest colors, which are hard to see on small marks.
 */
export function getAnnotationCategoryColors(theme: Theme): AnnotationCategoryColors {
  const [blurple, , , , , pink, salmon, orange, yellow, lime, green] =
    theme.tokens.dataviz.categorical[10];

  return {
    release: blurple,
    feature_flag_change: pink,
    sentry_outage: salmon,
    inbound_filter_change: yellow,
    custom: orange,
    infrastructure_change: green,
    sdk_update: lime,
  };
}

export function getAnnotationIconColors(theme: Theme): AnnotationCategoryColors {
  return {
    ...getAnnotationCategoryColors(theme),
    inbound_filter_change: theme.tokens.content.warning,
  };
}
