import {useCallback, useMemo, useState} from 'react';

import {useDroppedDataLayer} from 'sentry/components/droppedData/useDroppedDataLayer';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {hasLowConfidencePlottables} from 'sentry/views/explore/components/chart/extrapolationConfidenceFooter';

import type {AnnotationKind} from './annotations/types';
import {useAnnotationStats} from './annotations/useAnnotationStats';
import type {BandBucket} from './bands/bandShapes';
import type {ChartLayer, ChartLayersControlProps} from './chartLayersControl';

const ANOMALIES_LAYER = 'anomalies';
const CONFIDENCE_LAYER = 'confidence';

// Logs and Metrics charts don't show annotations yet.
const ANNOTATION_DATASETS = new Set<DiscoverDatasets>([DiscoverDatasets.SPANS]);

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
  const organization = useOrganization();
  const areAnnotationsEnabled =
    enabled &&
    ANNOTATION_DATASETS.has(dataset) &&
    organization.features.includes('timeseries-annotations');
  const stats = useAnnotationStats({dataset, interval, enabled: areAnnotationsEnabled});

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

  const isConfidenceEnabled =
    enabled &&
    CONFIDENCE_DATASETS.has(dataset) &&
    organization.features.includes('data-browsing-time-series-confidence');
  const [isConfidenceLayerOn, setIsConfidenceLayerOn] = useState(true);
  const hasLowConfidence = hasLowConfidencePlottables(plottables);
  const isConfidenceLayerSelected = hasLowConfidence && isConfidenceLayerOn;

  const isAnomaliesEnabled = enabled && defined(anomalies);
  // Off by default, since every chart that shows it makes a detection request
  const [isAnomaliesLayerOn, setIsAnomaliesLayerOn] = useState(false);
  const canShowAnomalies = isAnomaliesEnabled && !defined(anomalies.disabledReason);

  const droppedData = useDroppedDataLayer(
    {dataset, interval},
    {source, annotationKinds, enabled, hidden, showAnnotationTabs: areAnnotationsEnabled}
  );

  const annotationCounts = hidden ? undefined : stats?.counts;
  const pinnedAnnotations = hidden || !stats?.pinned.length ? undefined : stats.pinned;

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

  const {openContextDrawer} = droppedData;
  const onAnnotationClick = useCallback(
    ({start, end}: BandBucket) =>
      openContextDrawer({tab: 'annotations', focus: {start, end}}),
    [openContextDrawer]
  );

  return {
    droppedData,
    annotationCounts,
    pinnedAnnotations,
    layerControl,
    onAnnotationClick,
    showAnomalies: canShowAnomalies && isAnomaliesLayerOn,
    showConfidence: isConfidenceEnabled && isConfidenceLayerSelected,
  };
}
