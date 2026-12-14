import {useCallback, useMemo} from 'react';

import type {BandBucket} from 'sentry/components/charts/bands/bandShapes';
import type {ChartContextDrawerTarget} from 'sentry/components/charts/contextDrawer/chartContextDrawer';
import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {DATASET_SCOPES} from './timeseriesAnnotation';
import type {AnnotationKind} from './types';
import {useAnnotationStats} from './useAnnotationStats';

interface UseAnnotationLayerParams {
  dataset: DiscoverDatasets;
  enabled: boolean;
  hidden: boolean;
  interval: string;
}

/**
 * The releases, flag changes, and other annotations a time series chart draws
 * in its annotations band and as pinned markers, and the kinds of annotation
 * the chart context drawer lists.
 */
export function useAnnotationLayer({
  dataset,
  interval,
  enabled,
  hidden,
}: UseAnnotationLayerParams) {
  const organization = useOrganization();
  const isEnabled =
    enabled &&
    defined(DATASET_SCOPES[dataset]) &&
    organization.features.includes('timeseries-annotations');
  const {stats, isLoading} = useAnnotationStats({dataset, interval, enabled: isEnabled});

  const countedCategories = new Set(stats?.counts.map(({category}) => category));
  const hasReleases = countedCategories.has('release');
  const hasFlags = countedCategories.has('feature_flag_change');
  const hasChanges = [...countedCategories].some(
    category => category !== 'release' && category !== 'feature_flag_change'
  );

  const annotationKinds = useMemo(
    (): AnnotationKind[] => [
      ...(hasReleases ? ['release' as const] : []),
      ...(hasFlags ? ['flag' as const] : []),
      ...(hasChanges ? ['timeseriesAnnotation' as const] : []),
    ],
    [hasReleases, hasFlags, hasChanges]
  );

  const isShown = isEnabled && !hidden;

  return {
    isEnabled,
    isLoading: isShown && isLoading,
    annotationKinds,
    annotationCounts: isShown ? stats?.counts : undefined,
    pinnedAnnotations: isShown && stats?.pinned.length ? stats.pinned : undefined,
  };
}

/**
 * Opens the chart context drawer's Annotations tab, focused on the clicked
 * bucket of the annotations band or pinned marker.
 */
export function useAnnotationClick(
  openContextDrawer: (target?: ChartContextDrawerTarget) => void
) {
  return useCallback(
    ({start, end}: BandBucket) =>
      openContextDrawer({tab: 'annotations', focus: {start, end}}),
    [openContextDrawer]
  );
}
