import type {BandBucket} from 'sentry/components/charts/bands/bandShapes';

import type {TimeseriesAnnotationType} from './annotationAvailability';
import type {TimeseriesAnnotation} from './timeseriesAnnotation';

/**
 * What an annotation is: a release, or one of the timeseries annotation types.
 */
export type AnnotationCategory = 'release' | TimeseriesAnnotationType;

/**
 * Something that happened at a point in time and is drawn in the annotations
 * lane under a time series chart, whatever its source.
 */
export interface AnnotationItem {
  category: AnnotationCategory;
  id: string;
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

export interface ChartAnnotations {
  /**
   * How many annotations start in each chart bucket, drawn as a band under the
   * plot.
   */
  counts?: AnnotationCount[];
  /**
   * Keeps the annotations band's space, as an empty track, until `counts` arrive.
   */
  isLoading?: boolean;
  /**
   * Called with a bucket's range when it's clicked in the annotations band or on
   * a pinned marker.
   */
  onClick?: AnnotationClickHandler;
  /**
   * Annotations that get a marker on the plot, at the bucket they start in.
   */
  pinned?: AnnotationItem[];
}
