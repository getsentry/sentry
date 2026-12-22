import {useCallback} from 'react';

import type {ChartContextDrawerTarget} from 'sentry/components/charts/contextDrawer/chartContextDrawer';
import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {DATASET_SCOPES} from './timeseriesAnnotation';
import type {AnnotationClickHandler} from './types';
import {useAnnotationStats} from './useAnnotationStats';

interface UseAnnotationLayerParams {
  dataset: DiscoverDatasets;
  enabled: boolean;
  hidden: boolean;
  interval: string;
}

/**
 * The releases, flag changes, and other annotations a time series chart draws
 * in its annotations band and as pinned markers.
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

  const isShown = isEnabled && !hidden;

  return {
    isEnabled,
    isLoading: isShown && isLoading,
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
): AnnotationClickHandler {
  return useCallback(
    ({start, end}, clicked) =>
      openContextDrawer({tab: 'annotations', focus: {start, end}, clicked}),
    [openContextDrawer]
  );
}
