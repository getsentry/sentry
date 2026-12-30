import {useMemo, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {defined} from 'sentry/utils/defined';
import {DurationUnit} from 'sentry/utils/discover/fields';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useFetchSpanTimeSeries} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {useShouldSkipTimeseriesCache} from 'sentry/utils/timeSeries/useShouldSkipTimeseriesCache';
import {useChartInterval} from 'sentry/utils/useChartInterval';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {HeatMapSeries} from 'sentry/views/dashboards/widgets/common/types';
import type {HeatMapOverlayLine} from 'sentry/views/dashboards/widgets/heatMapWidget/heatMapWidgetVisualization';
import {HeatMap} from 'sentry/views/dashboards/widgets/heatMapWidget/plottables/heatMap';
import {calculateHeatMapBucketDimensions} from 'sentry/views/dashboards/widgets/heatMapWidget/utils/calculateHeatMapBucketDimensions';
import {mergeMetricUnit} from 'sentry/views/dashboards/widgets/heatMapWidget/utils/mergeMetricUnit';
import {heatMapApiOptions} from 'sentry/views/explore/hooks/heatMapApiOptions';
import {useExploreQuerySpeed} from 'sentry/views/explore/hooks/useExploreQuerySpeed';
import type {SamplingMode} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {dateTimeAsHeatMapWindow} from 'sentry/views/explore/metrics/hooks/partitionHeatMapWindows';
import type {Visualize} from 'sentry/views/explore/queryParams/visualize';
import {setExploreAttributeBounds} from 'sentry/views/explore/utils/setExploreAttributeBounds';
import {SpanFields} from 'sentry/views/insights/types';

import {
  getSpansHeatMapYAxis,
  isSpansHeatMap,
  type SpansHeatMapYAxis,
} from './spansHeatMap';
import {
  OUTLIER_CUTOFFS,
  OUTLIERS_OFF,
  useSpansHeatMapOutlierBound,
  type OutlierCutoffOption,
} from './useSpansHeatMapOutlierBound';

/**
 * Height, in pixels, of the plot in a `DEV_CHART_HEIGHT` chart, without the
 * header and footer. A fixed height means that a footer that wraps doesn't
 * change the buckets and refetch the heat map.
 */
const PLOT_HEIGHT = 309;

/**
 * Width, in pixels, of the borders and padding on both sides of the plot. Even
 * a small error in the width can pick a different interval.
 */
const PLOT_HORIZONTAL_INSET = 34;

const PERCENTILES = ['p99', 'p75', 'p50'] as const;

interface UseSpansHeatMapsOptions {
  enabled: boolean;
  query: string;
  visualizes: readonly Visualize[];
  /**
   * Width of the charts, with their borders. The buckets depend on it, so
   * nothing is fetched while it is 0.
   */
  width: number;
  samplingMode?: SamplingMode;
}

export type SpansHeatMapResult = ReturnType<typeof useSpansHeatMap>;
export type SpansHeatMapResults = Partial<Record<SpansHeatMapYAxis, SpansHeatMapResult>>;

/**
 * Fetches the heat maps of every visible heat map chart, by Y axis. Charts with
 * the same Y axis share a heat map and its outlier cutoff.
 */
export function useSpansHeatMaps({
  enabled,
  query,
  samplingMode,
  visualizes,
  width,
}: UseSpansHeatMapsOptions): SpansHeatMapResults {
  const organization = useOrganization();
  const {isReady: isQuerySpeedReady} = useExploreQuerySpeed();

  const visibleYAxes = visualizes
    .filter(visualize => visualize.visible && isSpansHeatMap(visualize, organization))
    .map(getSpansHeatMapYAxis);

  const sharedOptions = {query, samplingMode, width};
  const canFetch = enabled && isQuerySpeedReady;

  const duration = useSpansHeatMap({
    ...sharedOptions,
    enabled: canFetch && visibleYAxes.includes(SpanFields.SPAN_DURATION),
    yAxis: SpanFields.SPAN_DURATION,
  });
  const selfTime = useSpansHeatMap({
    ...sharedOptions,
    enabled: canFetch && visibleYAxes.includes(SpanFields.SPAN_SELF_TIME),
    yAxis: SpanFields.SPAN_SELF_TIME,
  });

  return {[SpanFields.SPAN_DURATION]: duration, [SpanFields.SPAN_SELF_TIME]: selfTime};
}

interface UseSpansHeatMapOptions {
  enabled: boolean;
  query: string;
  width: number;
  yAxis: SpansHeatMapYAxis;
  samplingMode?: SamplingMode;
}

function useSpansHeatMap({
  enabled,
  query,
  samplingMode,
  width,
  yAxis,
}: UseSpansHeatMapOptions) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [, , intervalOptions] = useChartInterval();

  const outlierBound = useSpansHeatMapOutlierBound({enabled, query, yAxis});
  const [selectedCutoff, setCutoff] = useState<OutlierCutoffOption>(OUTLIER_CUTOFFS[0]);
  const cutoff =
    selectedCutoff === OUTLIERS_OFF ||
    outlierBound.isPending ||
    defined(outlierBound.bounds[selectedCutoff])
      ? selectedCutoff
      : OUTLIERS_OFF;
  const yBounds = cutoff === OUTLIERS_OFF ? undefined : outlierBound.bounds[cutoff];

  const bucketDimensions = calculateHeatMapBucketDimensions(
    selection,
    {width: width - PLOT_HORIZONTAL_INSET, height: PLOT_HEIGHT},
    intervalOptions.map(option => option.value)
  );

  const {data, error, isPending} = useQuery({
    ...heatMapApiOptions({
      dataset: DiscoverDatasets.SPANS,
      organization,
      selection,
      timeWindow: dateTimeAsHeatMapWindow(selection.datetime),
      yAxis,
      // The endpoint clamps values outside the bounds into the edge rows, so
      // filter them out instead or they pile up into a solid band.
      query: yBounds
        ? setExploreAttributeBounds(query, yAxis, yBounds.yMin, yBounds.yMax)
        : query,
      referrer: 'api.explore.spans-heatmap',
      interval: bucketDimensions?.interval,
      sampling: samplingMode,
      yBuckets: bucketDimensions?.yBuckets,
      yMin: yBounds?.yMin,
      yMax: yBounds?.yMax,
    }),
    select: selectWithMillisecondUnit,
    // Wait for the bounds, so the heat map isn't fetched twice
    enabled: enabled && !(cutoff !== OUTLIERS_OFF && outlierBound.isPending),
  });

  const plottables = useMemo<[HeatMap] | null>(
    () => (data ? [new HeatMap(data)] : null),
    [data]
  );

  const skipCache = useShouldSkipTimeseriesCache(DiscoverDatasets.SPANS);
  const percentiles = useFetchSpanTimeSeries(
    {
      skipCache,
      yAxis: PERCENTILES.map(aggregate => `${aggregate}(${yAxis})` as const),
      query,
      interval: bucketDimensions?.interval,
      sampling: samplingMode,
      enabled: enabled && defined(bucketDimensions),
    },
    'api.explore.spans-heatmap-percentiles'
  );

  const overlayLines = useMemo<HeatMapOverlayLine[]>(
    () =>
      PERCENTILES.flatMap(aggregate => {
        const timeSeries = percentiles.data?.timeSeries.find(
          series => series.yAxis === `${aggregate}(${yAxis})`
        );
        return timeSeries
          ? [
              {
                name: aggregate,
                values: timeSeries.values.map(({timestamp, value}) => ({
                  timestamp,
                  value,
                })),
              },
            ]
          : [];
      }),
    [percentiles.data, yAxis]
  );

  return {
    error,
    isPending,
    outliers: {...outlierBound, cutoff, setCutoff},
    overlayLines,
    plottables,
  };
}

// We don't return a unit right now, the only selectable columns are currently in millis.
function selectWithMillisecondUnit(response: ApiResponse<HeatMapSeries>) {
  return mergeMetricUnit(response.json, DurationUnit.MILLISECOND);
}
