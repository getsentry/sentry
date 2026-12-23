import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {ANNOTATION_CATEGORY_ORDER} from './categories';
import type {AnnotationCategory} from './types';

export type TimeseriesAnnotationType =
  | 'inbound_filter_change'
  | 'infrastructure_change'
  | 'sdk_update'
  | 'custom'
  | 'feature_flag_change';

const TIMESERIES_ANNOTATION_TYPE_FEATURES: Partial<
  Record<TimeseriesAnnotationType, string>
> = {
  inbound_filter_change: 'timeseries-annotations-usecase-filter-change',
  feature_flag_change: 'timeseries-annotations-usecase-feature-flag-change',
};

/**
 * Annotation types are shown only once their feature flag is on, and types
 * without a flag are never shown.
 */
function isTimeseriesAnnotationTypeEnabled(
  annotationType: TimeseriesAnnotationType,
  organization: Organization
): boolean {
  const feature = TIMESERIES_ANNOTATION_TYPE_FEATURES[annotationType];
  return defined(feature) && organization.features.includes(feature);
}

export function enabledAnnotationCategories(
  organization: Organization
): AnnotationCategory[] {
  return ANNOTATION_CATEGORY_ORDER.filter(
    category =>
      category === 'release' || isTimeseriesAnnotationTypeEnabled(category, organization)
  );
}

export function annotationTypeParam(
  category: AnnotationCategory
): 'releases' | TimeseriesAnnotationType {
  return category === 'release' ? 'releases' : category;
}

export type TimeseriesAnnotationScope =
  | 'global'
  | 'spans'
  | 'logs'
  | 'tracemetrics'
  | 'errors'
  | 'occurrences';

export const DATASET_SCOPES: Partial<
  Record<DiscoverDatasets, TimeseriesAnnotationScope>
> = {
  [DiscoverDatasets.SPANS]: 'spans',
  [DiscoverDatasets.OURLOGS]: 'logs',
  [DiscoverDatasets.TRACEMETRICS]: 'tracemetrics',
  [DiscoverDatasets.ERRORS]: 'errors',
};
