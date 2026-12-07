import {useCallback, useMemo, useState} from 'react';

import {useDroppedDataLayer} from 'sentry/components/droppedData/useDroppedDataLayer';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {DroppedDataAnalyticsSource} from 'sentry/utils/analytics/exploreAnalyticsEvents';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {hasLowConfidencePlottables} from 'sentry/views/explore/components/chart/extrapolationConfidenceFooter';

import type {AnnotationItem, AnnotationKind} from './annotations/types';
import {useAnnotationItems} from './annotations/useAnnotationItems';
import type {AnnotationBucket} from './bands/bucketAnnotations';
import type {ChartLayer, ChartLayersControlProps} from './chartLayersControl';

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
  enabled?: boolean;
  hidden?: boolean;
}

/**
 * The context layers drawn on a time series chart, and the Layers control for
 * the ones people can turn off. The dataset and the organization's feature
 * flags decide which layers the chart offers.
 */
export function useChartLayers({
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
  const {
    release: releaseItems,
    flag: flagItems,
    timeseriesAnnotation: changeItems,
  } = useAnnotationItems({dataset, interval, enabled: areAnnotationsEnabled});

  const hasReleases = (releaseItems?.length ?? 0) > 0;
  const hasFlags = (flagItems?.length ?? 0) > 0;
  const hasChanges = (changeItems?.length ?? 0) > 0;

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

  const droppedData = useDroppedDataLayer(
    {dataset, interval},
    {source, annotationKinds, enabled, hidden, showAnnotationTabs: areAnnotationsEnabled}
  );

  const annotations = useMemo(() => {
    const items: AnnotationItem[] = hidden
      ? []
      : [...(releaseItems ?? []), ...(flagItems ?? []), ...(changeItems ?? [])];
    return items.length > 0 ? items : undefined;
  }, [hidden, releaseItems, flagItems, changeItems]);

  const confidenceLayer: ChartLayer | undefined = isConfidenceEnabled
    ? {
        value: CONFIDENCE_LAYER,
        label: t('Confidence'),
        selected: isConfidenceLayerSelected,
        disabled: !hasLowConfidence,
        tooltip: hasLowConfidence ? undefined : t('No low-confidence data in this chart'),
      }
    : undefined;

  function onLayerChange(value: string, selected: boolean) {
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

  const layerControl: ChartLayersControlProps | undefined = confidenceLayer
    ? {layers: [confidenceLayer], onChange: onLayerChange}
    : undefined;

  const {openContextDrawer} = droppedData;
  const onAnnotationClick = useCallback(
    ({start, end}: AnnotationBucket) =>
      openContextDrawer({tab: 'annotations', focus: {start, end}}),
    [openContextDrawer]
  );

  return {
    droppedData,
    annotations,
    layerControl,
    onAnnotationClick,
    showConfidence: isConfidenceEnabled && isConfidenceLayerSelected,
  };
}
