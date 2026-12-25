import type {ComponentType} from 'react';
import type {Theme} from '@emotion/react';
import {IconFilter} from '@sentry/icons/filter';
import {IconFlag} from '@sentry/icons/flag';
import {IconLightning} from '@sentry/icons/lightning';
import {IconReleases} from '@sentry/icons/releases';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {t} from 'sentry/locale';

import type {AnnotationCategory, AnnotationCount, AnnotationItem} from './types';

interface AnnotationCategoryConfig {
  icon: ComponentType<SVGIconProps>;
  itemLabel: string;
  label: string;
}

export const ANNOTATION_CATEGORIES: Record<AnnotationCategory, AnnotationCategoryConfig> =
  {
    release: {label: t('Releases'), itemLabel: t('Release'), icon: IconReleases},
    feature_flag_change: {
      label: t('Feature flags'),
      itemLabel: t('Feature flag'),
      icon: IconFlag,
    },
    inbound_filter_change: {
      label: t('Inbound filters'),
      itemLabel: t('Inbound filter change'),
      icon: IconFilter,
    },
    infrastructure_change: {
      label: t('Infrastructure changes'),
      itemLabel: t('Infrastructure change'),
      icon: IconLightning,
    },
    sdk_update: {
      label: t('SDK updates'),
      itemLabel: t('SDK update'),
      icon: IconLightning,
    },
    custom: {
      label: t('Custom annotations'),
      itemLabel: t('Custom annotation'),
      icon: IconLightning,
    },
  };

export const ANNOTATION_CATEGORY_ORDER = Object.keys(
  ANNOTATION_CATEGORIES
) as AnnotationCategory[];

export function annotationCategoriesIn(
  items: ReadonlyArray<Pick<AnnotationItem, 'category'>>
): AnnotationCategory[] {
  const categories = new Set(items.map(item => item.category));
  return ANNOTATION_CATEGORY_ORDER.filter(category => categories.has(category));
}

export function totalAnnotationCount(counts: readonly AnnotationCount[]): number {
  return counts.reduce((total, {count}) => total + count, 0);
}

export type AnnotationCategoryColors = Record<AnnotationCategory, string>;

/**
 * Gives each category a fixed color from the full categorical palette, so a
 * category looks the same in the chart and the list whatever else is shown.
 * Skips the palette's darkest colors, which are hard to see on small marks.
 */
export function getAnnotationCategoryColors(theme: Theme): AnnotationCategoryColors {
  const [blurple, , , , , pink, , orange, yellow, lime, green] =
    theme.tokens.dataviz.categorical[10];

  return {
    release: blurple,
    feature_flag_change: pink,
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
