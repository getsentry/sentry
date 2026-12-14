import type {ComponentType} from 'react';
import {IconFilter} from '@sentry/icons/filter';
import {IconFlag} from '@sentry/icons/flag';
import {IconLightning} from '@sentry/icons/lightning';
import {IconReleases} from '@sentry/icons/releases';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {t} from 'sentry/locale';

import type {
  AnnotationCategory,
  AnnotationCount,
  AnnotationItem,
  AnnotationKind,
} from './types';

interface AnnotationCategoryConfig {
  icon: ComponentType<SVGIconProps>;
  label: string;
}

export const ANNOTATION_CATEGORIES: Record<AnnotationCategory, AnnotationCategoryConfig> =
  {
    release: {label: t('Release'), icon: IconReleases},
    feature_flag_change: {label: t('Feature flags'), icon: IconFlag},
    inbound_filter_change: {label: t('Inbound filter change'), icon: IconFilter},
    infrastructure_change: {label: t('Infrastructure change'), icon: IconLightning},
    sdk_update: {label: t('SDK update'), icon: IconLightning},
    custom: {label: t('Custom'), icon: IconLightning},
  };

export function annotationCategoriesIn(
  items: ReadonlyArray<Pick<AnnotationItem, 'category'>>
): AnnotationCategory[] {
  const categories = new Set(items.map(item => item.category));
  return (Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[]).filter(category =>
    categories.has(category)
  );
}

export function annotationKindOf(category: AnnotationCategory): AnnotationKind {
  switch (category) {
    case 'release':
      return 'release';
    case 'feature_flag_change':
      return 'flag';
    default:
      return 'timeseriesAnnotation';
  }
}

export function totalAnnotationCount(counts: readonly AnnotationCount[]): number {
  return counts.reduce((total, {count}) => total + count, 0);
}
