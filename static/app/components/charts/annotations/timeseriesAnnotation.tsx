import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import type {AnnotationItem} from './types';

export type TimeseriesAnnotationType =
  | 'inbound_filter_change'
  | 'infrastructure_change'
  | 'sdk_update'
  | 'sentry_outage'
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
export function isTimeseriesAnnotationTypeEnabled(
  annotationType: TimeseriesAnnotationType,
  organization: Organization
): boolean {
  const feature = TIMESERIES_ANNOTATION_TYPE_FEATURES[annotationType];
  return defined(feature) && organization.features.includes(feature);
}

type TimeseriesAnnotationScope =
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

type TimeseriesAnnotationSeverity = 'low' | 'medium' | 'high';

/**
 * An external event that could explain a change in telemetry data, as
 * returned by `/organizations/{org}/timeseries-annotations/`.
 */
export interface TimeseriesAnnotation {
  annotationType: TimeseriesAnnotationType;
  createdBy: {id: string; type: 'user' | 'service_account'} | null;
  createdByLabel: string | null;
  dateAdded: string;
  dateUpdated: string;
  description: string;
  endTimestamp: string | null;
  environmentId: string | null;
  id: string;
  intervalType: 'point' | 'range';
  organizationId: string;
  pinned: boolean;
  projectId: string | null;
  scope: TimeseriesAnnotationScope;
  severity: TimeseriesAnnotationSeverity;
  startTimestamp: string;
  tags: Record<string, unknown> | null;
}

function timeseriesAnnotationEnd({
  intervalType,
  endTimestamp,
}: TimeseriesAnnotation): number | 'ongoing' | undefined {
  if (endTimestamp) {
    return new Date(endTimestamp).getTime();
  }
  return intervalType === 'range' ? 'ongoing' : undefined;
}

export function timeseriesAnnotationToItem(
  annotation: TimeseriesAnnotation
): AnnotationItem {
  const {id, annotationType, startTimestamp, description, tags} = annotation;
  if (annotationType === 'feature_flag_change') {
    return {
      id: `flag:${id}`,
      kind: 'flag',
      category: annotationType,
      start: new Date(startTimestamp).getTime(),
      title: typeof tags?.flag === 'string' ? tags.flag : description,
      action: typeof tags?.action === 'string' ? tags.action : undefined,
      pinned: annotation.pinned,
    };
  }

  return {
    id: `timeseriesAnnotation:${id}`,
    kind: 'timeseriesAnnotation',
    category: annotationType,
    start: new Date(startTimestamp).getTime(),
    end: timeseriesAnnotationEnd(annotation),
    title: description,
    environmentId: annotation.environmentId,
    pinned: annotation.pinned,
    severity: annotation.severity,
  };
}
