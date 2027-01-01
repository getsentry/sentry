import {useState} from 'react';

import {useDroppedDataLayer} from 'sentry/components/droppedData/useDroppedDataLayer';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {hasLowConfidencePlottables} from 'sentry/views/explore/components/chart/extrapolationConfidenceFooter';

import type {ChartAnnotations} from './annotations/types';
import {useAnnotationClick, useAnnotationLayer} from './annotations/useAnnotationLayer';
import type {ChartLayer, ChartLayersControlProps} from './chartLayersControl';

const ANOMALIES_LAYER = 'anomalies';
const CONFIDENCE_LAYER = 'confidence';

// Only sampled, extrapolated datasets have low-confidence data points.
const CONFIDENCE_DATASETS = new Set<DiscoverDatasets>([
  DiscoverDatasets.SPANS,
  DiscoverDatasets.OURLOGS,
  DiscoverDatasets.TRACEMETRICS,
]);

interface UseChartLayersParams {
  dataset: DiscoverDatasets;
  interval: string;
  /**
   * The chart's plotted data. The Confidence layer can only be selected when some of it is low confidence.
   */
  plottables: Array<Pick<Plottable, 'confidence'>>;
  source: DroppedDataAnalyticsSource;
  anomalies?: {disabledReason?: string};
  enabled?: boolean;
  hidden?: boolean;
  /**
   * What the chart draws. Heat maps can only draw the Confidence layer.
   */
  visualization?: 'timeSeries' | 'heatMap';
}

/**
 * The context layers drawn on a chart, and the Layers control for the ones
 * people can turn off. The visualization, the dataset, and the organization's
 * feature flags decide which layers the chart offers.
 */
export function useChartLayers({
  anomalies,
  dataset,
  interval,
  plottables,
  source,
  enabled = true,
  hidden = false,
  visualization = 'timeSeries',
}: UseChartLayersParams) {
  const organization = useOrganization();
  const areTimeSeriesLayersEnabled = enabled && visualization === 'timeSeries';
  const annotationLayer = useAnnotationLayer({
    dataset,
    interval,
    enabled: areTimeSeriesLayersEnabled,
    hidden,
  });

  const isConfidenceEnabled =
    enabled &&
    CONFIDENCE_DATASETS.has(dataset) &&
    organization.features.includes('data-browsing-time-series-confidence');
  const [isConfidenceLayerOn, setIsConfidenceLayerOn] = useState(true);
  const hasLowConfidence = hasLowConfidencePlottables(plottables);
  const isConfidenceLayerSelected = hasLowConfidence && isConfidenceLayerOn;

  const isAnomaliesEnabled = areTimeSeriesLayersEnabled && defined(anomalies);
  // Off by default, since every chart that shows it makes a detection request
  const [isAnomaliesLayerOn, setIsAnomaliesLayerOn] = useState(false);
  const canShowAnomalies = isAnomaliesEnabled && !defined(anomalies.disabledReason);

  const droppedData = useDroppedDataLayer(
    {dataset, interval},
    {
      source,
      enabled: areTimeSeriesLayersEnabled,
      hidden,
      showAnnotationTabs: annotationLayer.isEnabled,
    }
  );

  const confidenceLayer: ChartLayer | undefined = isConfidenceEnabled
    ? {
        value: CONFIDENCE_LAYER,
        label: t('Confidence'),
        selected: isConfidenceLayerSelected,
        disabled: !hasLowConfidence,
        tooltip: hasLowConfidence ? undefined : t('No low-confidence data in this chart'),
      }
    : undefined;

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
    if (value === CONFIDENCE_LAYER) {
      setIsConfidenceLayerOn(selected);
      trackAnalytics('explore.confidence.layer_toggled', {
        organization,
        dataset,
        source,
        selected,
      });
    }
  }

  const layers = [anomaliesLayer, confidenceLayer].filter(defined);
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
    showConfidence: isConfidenceEnabled && isConfidenceLayerSelected,
  };
}
