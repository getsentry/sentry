import {useCallback} from 'react';

import type {AnnotationKind} from 'sentry/components/charts/annotations/types';
import type {ChartContextDrawerTarget} from 'sentry/components/charts/contextDrawer/chartContextDrawer';
import {useChartContextDrawer} from 'sentry/components/charts/contextDrawer/useChartContextDrawer';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {hasDroppedData} from './buckets';
import type {DroppedDataFilterNoteProps} from './droppedDataFilterNote';
import type {DroppedDataProps} from './types';
import {useDroppedData, type UseDroppedDataParams} from './useDroppedData';

const SUPPORTED_DATASETS = new Set<DiscoverDatasets>([
  DiscoverDatasets.ERRORS,
  DiscoverDatasets.OURLOGS,
  DiscoverDatasets.SPANS,
  DiscoverDatasets.TRACEMETRICS,
]);

interface UseDroppedDataLayerParams extends UseDroppedDataParams {
  environments?: string[];
}

interface UseDroppedDataLayerOptions {
  source: DroppedDataAnalyticsSource;
  annotationKinds?: readonly AnnotationKind[];
  enabled?: boolean;
  hidden?: boolean;
  showAnnotationTabs?: boolean;
}

interface DroppedDataLayer {
  band: DroppedDataProps | undefined;
  filterNote: Pick<DroppedDataFilterNoteProps, 'dataset' | 'environments'> | undefined;
  isLoaded: boolean;
  isLoading: boolean;
  openContextDrawer: (target?: ChartContextDrawerTarget) => void;
}

/**
 * Everything a chart needs to show the dropped data band and its filter note.
 */
export function useDroppedDataLayer(
  {environments, ...params}: UseDroppedDataLayerParams,
  {
    source,
    annotationKinds,
    enabled = true,
    hidden = false,
    showAnnotationTabs = false,
  }: UseDroppedDataLayerOptions
): DroppedDataLayer {
  const {dataset} = params;
  const isEnabled = enabled && SUPPORTED_DATASETS.has(dataset);
  const {droppedEvents, acceptedEvents, isLoading} = useDroppedData(params, {
    enabled: isEnabled,
  });
  const openContextDrawer = useChartContextDrawer(params, {
    source,
    annotationKinds,
    enabled: isEnabled || showAnnotationTabs,
    showAnnotationTabs,
    showDroppedDataTab: isEnabled,
  });
  const openDroppedDataTab = useCallback(() => openContextDrawer(), [openContextDrawer]);

  const isBandShown =
    isEnabled && !hidden && hasDroppedData(droppedEvents, acceptedEvents);

  return {
    band: isBandShown
      ? {dataset, droppedEvents, acceptedEvents, onClick: openDroppedDataTab}
      : undefined,
    openContextDrawer,
    filterNote: isBandShown ? {dataset, environments} : undefined,
    isLoaded: isEnabled && defined(droppedEvents),
    isLoading: isEnabled && !hidden && isLoading,
  };
}
