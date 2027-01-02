import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {DATASET_SCOPES} from './annotationAvailability';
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
    counts: isShown ? stats?.counts : undefined,
    pinned: isShown && stats?.pinned.length ? stats.pinned : undefined,
  };
}
