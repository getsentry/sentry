import {useState} from 'react';

import {useDroppedDataLayer} from 'sentry/components/droppedData/useDroppedDataLayer';
import {t} from 'sentry/locale';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {hasLowConfidencePlottables} from 'sentry/views/explore/components/chart/extrapolationConfidenceFooter';

import type {ChartAnnotations} from './annotations/types';
import {useAnnotationClick, useAnnotationLayer} from './annotations/useAnnotationLayer';
import type {ChartLayer, ChartLayersControlProps} from './chartLayersControl';
import {useConfidenceLayer} from './useConfidenceLayer';

const ANOMALIES_LAYER = 'anomalies';

interface UseChartLayersParams {
  dataset: DiscoverDatasets;
  interval: string;
  /**
   * The chart's plotted data. The Confidence layer can only be selected when some of it is low confidence.
   */
  plottables: Plottable[];
  source: DroppedDataAnalyticsSource;
  anomalies?: {disabledReason?: string};
  enabled?: boolean;
  hidden?: boolean;
}

/**
 * The context layers drawn on a time series chart, and the Layers control for
 * the ones people can turn off. The dataset and the organization's feature
 * flags decide which layers the chart offers.
 */
export function useChartLayers({
  anomalies,
  dataset,
  interval,
  plottables,
  source,
  enabled = true,
  hidden = false,
}: UseChartLayersParams) {
  const annotationLayer = useAnnotationLayer({dataset, interval, enabled, hidden});

  const confidence = useConfidenceLayer({
    dataset,
    source,
    enabled,
    hasLowConfidence: hasLowConfidencePlottables(plottables),
  });

  const isAnomaliesEnabled = enabled && defined(anomalies);
  // Off by default, since every chart that shows it makes a detection request
  const [isAnomaliesLayerOn, setIsAnomaliesLayerOn] = useState(false);
  const canShowAnomalies = isAnomaliesEnabled && !defined(anomalies.disabledReason);

  const droppedData = useDroppedDataLayer(
    {dataset, interval},
    {source, enabled, hidden, showAnnotationTabs: annotationLayer.isEnabled}
  );

  const anomaliesLayer: ChartLayer | undefined = isAnomaliesEnabled
    ? {
        value: ANOMALIES_LAYER,
        label: t('Anomalies'),
        selected: canShowAnomalies && isAnomaliesLayerOn,
        disabled: !canShowAnomalies,
        tooltip: anomalies.disabledReason,
      }
    : undefined;

  function onLayerChange(value: string, selected: boolean) {
    if (value === ANOMALIES_LAYER) {
      setIsAnomaliesLayerOn(selected);
    }
    confidence.onLayerChange(value, selected);
  }

  const layers = [anomaliesLayer, confidence.layer].filter(defined);
  const layerControl: ChartLayersControlProps | undefined =
    layers.length > 0 ? {layers, onChange: onLayerChange} : undefined;

  const onAnnotationClick = useAnnotationClick(droppedData.openContextDrawer);

  const annotations: ChartAnnotations | undefined = annotationLayer.isEnabled
    ? {
        counts: annotationLayer.counts,
        isLoading: annotationLayer.isLoading,
        onClick: onAnnotationClick,
        pinned: annotationLayer.pinned,
      }
    : undefined;

  return {
    annotations,
    droppedData,
    layerControl,
    showAnomalies: canShowAnomalies && isAnomaliesLayerOn,
    showConfidence: confidence.showConfidence,
  };
}
