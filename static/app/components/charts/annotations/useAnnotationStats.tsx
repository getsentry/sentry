import {skipToken, useQuery} from '@tanstack/react-query';

import {chartStaleTime} from 'sentry/components/charts/chartStaleTime';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ANNOTATION_CATEGORIES} from './kinds';
import {
  DATASET_SCOPES,
  isTimeseriesAnnotationTypeEnabled,
  timeseriesAnnotationToItem,
  type TimeseriesAnnotation,
  type TimeseriesAnnotationType,
} from './timeseriesAnnotation';
import type {AnnotationCategory, AnnotationCount, AnnotationItem} from './types';

const CATEGORIES = Object.keys(ANNOTATION_CATEGORIES) as AnnotationCategory[];

type StatsCountKey = 'releases' | TimeseriesAnnotationType;

interface AnnotationStatsBucket extends Partial<Record<StatsCountKey, number>> {
  bucketEnd: number;
  bucketStart: number;
  pinned?: TimeseriesAnnotation[];
}

interface AnnotationStats {
  counts: AnnotationCount[];
  pinned: AnnotationItem[];
}

function statsKey(category: AnnotationCategory): StatsCountKey {
  return category === 'release' ? 'releases' : category;
}

function selectAnnotationStats({
  json,
}: ApiResponse<AnnotationStatsBucket[]>): AnnotationStats {
  return {
    counts: json.flatMap(bucket =>
      CATEGORIES.flatMap(category => {
        const count = bucket[statsKey(category)] ?? 0;
        return count > 0 ? [{category, count, start: bucket.bucketStart * 1000}] : [];
      })
    ),
    pinned: json.flatMap(bucket => bucket.pinned ?? []).map(timeseriesAnnotationToItem),
  };
}

interface UseAnnotationStatsParams {
  dataset: DiscoverDatasets;
  enabled: boolean;
  interval: string;
}

/**
 * Everything the annotations band and the pinned markers draw, in one
 * request: per-bucket counts of releases and annotations, and the pinned
 * annotations. Timeseries annotation types are only included once their
 * feature flag is on.
 */
export function useAnnotationStats({
  dataset,
  interval,
  enabled,
}: UseAnnotationStatsParams) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const datasetScope = DATASET_SCOPES[dataset];
  const annotationTypes = CATEGORIES.filter(
    category =>
      category === 'release' || isTimeseriesAnnotationTypeEnabled(category, organization)
  ).map(statsKey);

  const {data} = useQuery({
    ...apiOptions.as<AnnotationStatsBucket[]>()(
      '/organizations/$organizationIdOrSlug/timeseries-annotations/stats/',
      {
        path:
          enabled && datasetScope ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {
          ...normalizeDateTimeParams(selection.datetime),
          project: selection.projects,
          environment: selection.environments,
          interval,
          annotationType: annotationTypes,
          scope: [datasetScope, 'global'],
        },
        staleTime: chartStaleTime(selection.datetime, interval),
      }
    ),
    select: selectAnnotationStats,
  });

  return data;
}
