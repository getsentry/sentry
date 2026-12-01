import type {ComponentType} from 'react';
import {IconFilter} from '@sentry/icons/filter';
import {IconFire} from '@sentry/icons/fire';
import {IconFlag} from '@sentry/icons/flag';
import {IconLightning} from '@sentry/icons/lightning';
import {IconReleases} from '@sentry/icons/releases';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {t} from 'sentry/locale';

import type {AnnotationCategory, AnnotationItem, AnnotationKind} from './types';

export const ANNOTATION_KINDS: AnnotationKind[] = [
  'release',
  'flag',
  'timeseriesAnnotation',
];

export const ANNOTATION_KIND_LABELS: Record<AnnotationKind, string> = {
  release: t('Releases'),
  flag: t('Flags'),
  timeseriesAnnotation: t('Changes'),
};

interface AnnotationCategoryConfig {
  icon: ComponentType<SVGIconProps>;
  label: string;
}

export const ANNOTATION_CATEGORIES: Record<AnnotationCategory, AnnotationCategoryConfig> =
  {
    release: {label: t('Release'), icon: IconReleases},
    feature_flag_change: {label: t('Feature flag change'), icon: IconFlag},
    sentry_outage: {label: t('Sentry outage'), icon: IconFire},
    inbound_filter_change: {label: t('Inbound filter change'), icon: IconFilter},
    infrastructure_change: {label: t('Infrastructure change'), icon: IconLightning},
    sdk_update: {label: t('SDK update'), icon: IconLightning},
    custom: {label: t('Custom'), icon: IconLightning},
  };

export function annotationCategoriesIn(
  items: readonly AnnotationItem[]
): AnnotationCategory[] {
  const categories = new Set(items.map(item => item.category));
  return (Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[]).filter(category =>
    categories.has(category)
  );
}
