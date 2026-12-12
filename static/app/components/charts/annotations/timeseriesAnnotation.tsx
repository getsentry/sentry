import {reasonTitle} from 'sentry/components/droppedData/reasonInfo';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {ANNOTATION_CATEGORIES} from './kinds';
import type {AnnotationCategory, AnnotationItem} from './types';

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
  return (Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[]).filter(
    category =>
      category === 'release' || isTimeseriesAnnotationTypeEnabled(category, organization)
  );
}

export function annotationTypeParam(
  category: AnnotationCategory
): 'releases' | TimeseriesAnnotationType {
  return category === 'release' ? 'releases' : category;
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
  title: string;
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

/**
 * A release in the annotations list. Releases aren't stored annotations, so
 * the list leaves out the fields they don't have.
 */
interface ReleaseAnnotation extends Pick<
  TimeseriesAnnotation,
  | 'dateAdded'
  | 'description'
  | 'endTimestamp'
  | 'id'
  | 'intervalType'
  | 'organizationId'
  | 'pinned'
  | 'startTimestamp'
  | 'title'
> {
  annotationType: 'releases';
}

/**
 * A row of `/organizations/{org}/timeseries-annotations/`, which lists releases
 * alongside the stored annotations.
 */
export type AnnotationListRow = TimeseriesAnnotation | ReleaseAnnotation;

function builtinFilterLabel(filter: string): string {
  // The dropped data drawer calls this "Filtered transaction", after the drop reason.
  return filter === 'filtered-transaction'
    ? t('Health check filter')
    : reasonTitle(filter);
}

// Matches the producer's wording in `inbound_filter_change.py`. The title
// already names the filter, so the description drops the name.
const FILTER_DESCRIPTION =
  /^(Built-in|Custom) filter '.*' (for .+ (?:created|updated|deleted))$/;

/**
 * Built-in filters are titled by key (`web-crawlers updated`), so swap in the
 * filter's display name.
 */
function inboundFilterText({
  title,
  description,
  tags,
}: TimeseriesAnnotation): Pick<TimeseriesAnnotation, 'title' | 'description'> {
  const filter = tags?.filter;
  return {
    title:
      typeof filter === 'string' && filter
        ? title.replace(filter, builtinFilterLabel(filter))
        : title,
    description: description.replace(FILTER_DESCRIPTION, '$1 filter $2'),
  };
}

export function timeseriesAnnotationToItem(
  annotation: AnnotationListRow
): AnnotationItem {
  const {id, startTimestamp} = annotation;
  const {title, description} =
    annotation.annotationType === 'inbound_filter_change'
      ? inboundFilterText(annotation)
      : annotation;
  const text = title ? {title, description} : {title: description};
  const start = new Date(startTimestamp).getTime();

  switch (annotation.annotationType) {
    case 'releases':
      return {id: `release:${id}`, kind: 'release', category: 'release', start, ...text};
    case 'feature_flag_change':
      return {
        id: `flag:${id}`,
        kind: 'flag',
        category: annotation.annotationType,
        start,
        ...text,
        pinned: annotation.pinned,
      };
    default:
      return {
        id: `timeseriesAnnotation:${id}`,
        kind: 'timeseriesAnnotation',
        category: annotation.annotationType,
        start,
        end: timeseriesAnnotationEnd(annotation),
        ...text,
        environmentId: annotation.environmentId,
        pinned: annotation.pinned,
        severity: annotation.severity,
      };
  }
}
