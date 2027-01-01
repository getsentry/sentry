import {useCallback, useState} from 'react';

import type {ChartAnnotations} from 'sentry/components/charts/annotations/types';
import {
  useAnnotationClick,
  useAnnotationLayer,
} from 'sentry/components/charts/annotations/useAnnotationLayer';
import type {
  ChartLayer,
  ChartLayersControlProps,
} from 'sentry/components/charts/chartLayersControl';
import {useDroppedDataLayer} from 'sentry/components/droppedData/useDroppedDataLayer';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import {DisplayType, WidgetType, type Widget} from 'sentry/views/dashboards/types';

const RELEASES_LAYER = 'releases';
const CONFIDENCE_LAYER = 'confidence';

// Only sampled, extrapolated datasets have low-confidence data points.
const CONFIDENCE_WIDGET_TYPES = new Set<WidgetType>([
  WidgetType.SPANS,
  WidgetType.LOGS,
  WidgetType.TRACEMETRICS,
]);

// Only these widget datasets map to an Outcomes category on the backend
// (DATASET_TO_CATEGORY in data_annotations.py). Everything else gets no band.
export const WIDGET_TYPE_TO_DROPPED_DATA_DATASET: Partial<
  Record<WidgetType, DiscoverDatasets>
> = {
  [WidgetType.SPANS]: DiscoverDatasets.SPANS,
  [WidgetType.LOGS]: DiscoverDatasets.OURLOGS,
  [WidgetType.TRACEMETRICS]: DiscoverDatasets.TRACEMETRICS,
  [WidgetType.ERRORS]: DiscoverDatasets.ERRORS,
};

interface UseWidgetChartLayersParams {
  widget: Widget;
  enabled?: boolean;
  hidden?: boolean;
  interval?: string;
}

export function useWidgetChartLayers({
  widget,
  interval,
  enabled = true,
  hidden = false,
}: UseWidgetChartLayersParams) {
  const organization = useOrganization();
  const [isReleasesLayerOn, setIsReleasesLayerOn] = useState(true);
  const [isConfidenceLayerOn, setIsConfidenceLayerOn] = useState(true);
  // Heat maps can only draw the Confidence layer.
  const isTimeSeries = widget.displayType !== DisplayType.HEATMAP;

  // The bands reflect the page filters, not this widget's own projects/query, so
  // they won't follow a fullscreen zoom. Parameterize useDroppedData for
  // per-widget scope before GA.
  const droppedDataDataset = widget.widgetType
    ? WIDGET_TYPE_TO_DROPPED_DATA_DATASET[widget.widgetType]
    : undefined;
  const dataset = droppedDataDataset ?? DiscoverDatasets.SPANS;
  const annotationLayer = useAnnotationLayer({
    dataset,
    interval: interval ?? '',
    enabled: enabled && isTimeSeries && defined(droppedDataDataset),
    hidden,
  });
  const droppedData = useDroppedDataLayer(
    {dataset, interval: interval ?? ''},
    {
      source: 'dashboards',
      enabled:
        enabled &&
        isTimeSeries &&
        defined(droppedDataDataset) &&
        organization.features.includes('dashboards-data-fidelity-annotations'),
      hidden,
      showAnnotationTabs: annotationLayer.isEnabled,
    }
  );
  const onAnnotationClick = useAnnotationClick(droppedData.openContextDrawer);

  // Stable so the memoized VisualizationWidget doesn't re-render on every pass.
  const onLayerChange = useCallback(
    (value: string, selected: boolean) => {
      if (value === RELEASES_LAYER) {
        setIsReleasesLayerOn(selected);
        trackAnalytics('releases.bubbles_legend', {organization, selected});
      } else if (value === CONFIDENCE_LAYER) {
        setIsConfidenceLayerOn(selected);
        trackAnalytics('explore.confidence.layer_toggled', {
          organization,
          dataset,
          source: 'dashboards',
          selected,
        });
      }
    },
    [organization, dataset]
  );

  // Releases are drawn in the annotations band when it's shown.
  const supportsReleases =
    isTimeSeries &&
    widget.widgetType !== WidgetType.PREPROD_APP_SIZE &&
    !annotationLayer.isEnabled;
  const supportsConfidence =
    defined(widget.widgetType) &&
    CONFIDENCE_WIDGET_TYPES.has(widget.widgetType) &&
    organization.features.includes('data-browsing-time-series-confidence');
  const layers: ChartLayer[] = enabled
    ? [
        ...(supportsReleases
          ? [{value: RELEASES_LAYER, label: t('Releases'), selected: isReleasesLayerOn}]
          : []),
        ...(supportsConfidence
          ? [
              {
                value: CONFIDENCE_LAYER,
                label: t('Confidence'),
                selected: isConfidenceLayerOn,
              },
            ]
          : []),
      ]
    : [];

  const layerControl: ChartLayersControlProps | undefined =
    layers.length > 0 ? {layers, onChange: onLayerChange} : undefined;

  const annotations: ChartAnnotations | undefined = annotationLayer.isEnabled
    ? {
        counts: annotationLayer.counts,
        isLoading: annotationLayer.isLoading,
        onClick: onAnnotationClick,
        pinned: annotationLayer.pinned,
      }
    : undefined;

  return {
    showReleases: supportsReleases && isReleasesLayerOn,
    showConfidence: enabled && supportsConfidence && isConfidenceLayerOn,
    droppedData,
    annotations,
    layerControl,
  };
}
