import type {BandBucket} from 'sentry/components/charts/bands/bandShapes';

import type {
  TimeseriesAnnotation,
  TimeseriesAnnotationType,
} from './timeseriesAnnotation';

export type AnnotationKind = 'release' | 'flag' | 'timeseriesAnnotation';

/**
 * What an annotation is, more specific than its kind: each timeseries
 * annotation type is its own category.
 */
export type AnnotationCategory = 'release' | TimeseriesAnnotationType;

/**
 * Something that happened at a point in time and is drawn in the annotations
 * lane under a time series chart, whatever its source.
 */
export interface AnnotationItem {
  category: AnnotationCategory;
  id: string;
  kind: AnnotationKind;
  start: number;
  title: string;
  description?: string;
  end?: number | 'ongoing';
  environmentId?: TimeseriesAnnotation['environmentId'];
  pinned?: TimeseriesAnnotation['pinned'];
  severity?: TimeseriesAnnotation['severity'];
}

export interface AnnotationCount {
  category: AnnotationCategory;
  count: number;
  start: number;
}

export interface AnnotationClickDetails {
  categories: AnnotationCategory[];
  count: number;
  element: 'band' | 'marker';
}

export type AnnotationClickHandler = (
  range: BandBucket,
  details: AnnotationClickDetails
) => void;
