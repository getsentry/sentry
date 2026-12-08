import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  isTimeseriesAnnotationTypeEnabled,
  timeseriesAnnotationToItem,
} from './timeseriesAnnotation';
import type {AnnotationItem, AnnotationKind} from './types';
import {useTimeseriesAnnotations} from './useTimeseriesAnnotations';

type AnnotationItemsByKind = Partial<Record<AnnotationKind, AnnotationItem[]>>;

interface UseAnnotationItemsParams {
  dataset: DiscoverDatasets;
  enabled: boolean;
  interval: string;
}

export function useAnnotationItems({
  dataset,
  interval,
  enabled,
}: UseAnnotationItemsParams): AnnotationItemsByKind {
  const organization = useOrganization();
  const items = useTimeseriesAnnotations({dataset, interval, enabled})
    ?.filter(
      row =>
        row.annotationType === 'releases' ||
        isTimeseriesAnnotationTypeEnabled(row.annotationType, organization)
    )
    .map(timeseriesAnnotationToItem);

  return {
    release: items?.filter(item => item.kind === 'release'),
    flag: items?.filter(item => item.kind === 'flag'),
    timeseriesAnnotation: items?.filter(item => item.kind === 'timeseriesAnnotation'),
  };
}
