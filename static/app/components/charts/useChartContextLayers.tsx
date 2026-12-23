import {useCallback} from 'react';

import {
  supportsDroppedData,
  useDroppedDataLayer,
} from 'sentry/components/droppedData/useDroppedDataLayer';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';

import type {AnnotationClickHandler, ChartAnnotations} from './annotations/types';
import {useAnnotationLayer} from './annotations/useAnnotationLayer';
import {useChartContextDrawer} from './contextDrawer/useChartContextDrawer';

interface UseChartContextLayersParams {
  dataset: DiscoverDatasets;
  interval: string;
  source: DroppedDataAnalyticsSource;
  droppedDataEnabled?: boolean;
  enabled?: boolean;
  hidden?: boolean;
}

/**
 * The annotations band and dropped data band on a time series chart, and the
 * chart context drawer that clicking either one opens.
 */
export function useChartContextLayers({
  dataset,
  interval,
  source,
  droppedDataEnabled = true,
  enabled = true,
  hidden = false,
}: UseChartContextLayersParams) {
  const annotationLayer = useAnnotationLayer({dataset, interval, enabled, hidden});
  const isDroppedDataEnabled = enabled && droppedDataEnabled;
  const showDroppedDataTab = isDroppedDataEnabled && supportsDroppedData(dataset);

  const openContextDrawer = useChartContextDrawer(
    {dataset, interval},
    {
      source,
      enabled: annotationLayer.isEnabled || showDroppedDataTab,
      showAnnotationTabs: annotationLayer.isEnabled,
      showDroppedDataTab,
    }
  );
  const openDroppedDataTab = useCallback(() => openContextDrawer(), [openContextDrawer]);
  const onAnnotationClick = useCallback<AnnotationClickHandler>(
    ({start, end}, clicked) =>
      openContextDrawer({tab: 'annotations', focus: {start, end}, clicked}),
    [openContextDrawer]
  );

  const droppedData = useDroppedDataLayer(
    {dataset, interval},
    {enabled: isDroppedDataEnabled, hidden, onClick: openDroppedDataTab}
  );

  const annotations: ChartAnnotations | undefined = annotationLayer.isEnabled
    ? {
        counts: annotationLayer.counts,
        isLoading: annotationLayer.isLoading,
        onClick: onAnnotationClick,
        pinned: annotationLayer.pinned,
      }
    : undefined;

  return {annotations, droppedData};
}
