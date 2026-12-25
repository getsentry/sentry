import {useState} from 'react';

import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {ChartLayer} from './chartLayersControl';

const CONFIDENCE_LAYER = 'confidence';

// Only sampled, extrapolated datasets have low-confidence data points.
const CONFIDENCE_DATASETS = new Set<DiscoverDatasets>([
  DiscoverDatasets.SPANS,
  DiscoverDatasets.OURLOGS,
  DiscoverDatasets.TRACEMETRICS,
]);

interface UseConfidenceLayerParams {
  dataset: DiscoverDatasets;
  /**
   * Whether the chart plots any low confidence data. The layer can only be
   * selected when it does.
   */
  hasLowConfidence: boolean;
  source: DroppedDataAnalyticsSource;
  enabled?: boolean;
}

/**
 * The layer that marks low confidence data on a chart. `layer` is `undefined`
 * when the chart doesn't offer it.
 */
export function useConfidenceLayer({
  dataset,
  hasLowConfidence,
  source,
  enabled = true,
}: UseConfidenceLayerParams) {
  const organization = useOrganization();
  const [isLayerOn, setIsLayerOn] = useState(true);

  const isAvailable =
    enabled &&
    CONFIDENCE_DATASETS.has(dataset) &&
    organization.features.includes('data-browsing-time-series-confidence');
  const isSelected = hasLowConfidence && isLayerOn;

  const layer: ChartLayer | undefined = isAvailable
    ? {
        value: CONFIDENCE_LAYER,
        label: t('Confidence'),
        selected: isSelected,
        disabled: !hasLowConfidence,
        tooltip: hasLowConfidence ? undefined : t('No low-confidence data in this chart'),
      }
    : undefined;

  function onLayerChange(value: string, selected: boolean) {
    if (value !== CONFIDENCE_LAYER) {
      return;
    }
    setIsLayerOn(selected);
    trackAnalytics('explore.confidence.layer_toggled', {
      organization,
      dataset,
      source,
      selected,
    });
  }

  return {layer, onLayerChange, showConfidence: isAvailable && isSelected};
}
