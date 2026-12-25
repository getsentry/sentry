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

export function supportsDroppedData(dataset: DiscoverDatasets) {
  return SUPPORTED_DATASETS.has(dataset);
}

interface UseDroppedDataLayerParams extends UseDroppedDataParams {
  environments?: string[];
}

interface UseDroppedDataLayerOptions {
  enabled?: boolean;
  hidden?: boolean;
  onClick?: () => void;
}

interface DroppedDataLayer {
  band: DroppedDataProps | undefined;
  filterNote: Pick<DroppedDataFilterNoteProps, 'dataset' | 'environments'> | undefined;
  isLoaded: boolean;
  isLoading: boolean;
}

/**
 * Everything a chart needs to show the dropped data band and its filter note.
 */
export function useDroppedDataLayer(
  {environments, ...params}: UseDroppedDataLayerParams,
  {enabled = true, hidden = false, onClick}: UseDroppedDataLayerOptions = {}
): DroppedDataLayer {
  const {dataset} = params;
  const isEnabled = enabled && supportsDroppedData(dataset);
  const {droppedEvents, acceptedEvents, isLoading} = useDroppedData(params, {
    enabled: isEnabled,
  });

  const isBandShown =
    isEnabled && !hidden && hasDroppedData(droppedEvents, acceptedEvents);

  return {
    band: isBandShown ? {dataset, droppedEvents, acceptedEvents, onClick} : undefined,
    filterNote: isBandShown ? {dataset, environments} : undefined,
    isLoaded: isEnabled && defined(droppedEvents),
    isLoading: isEnabled && !hidden && isLoading,
  };
}
