import {useQueries} from '@tanstack/react-query';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {defined} from 'sentry/utils/defined';
import {DurationUnit} from 'sentry/utils/discover/fields';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useFetchSpanTimeSeries} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {useShouldSkipTimeseriesCache} from 'sentry/utils/timeSeries/useShouldSkipTimeseriesCache';
import {useChartInterval} from 'sentry/utils/useChartInterval';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {
  HeatMapSeries,
  TimeSeries,
} from 'sentry/views/dashboards/widgets/common/types';
import {calculateHeatMapBucketDimensions} from 'sentry/views/dashboards/widgets/heatMapWidget/utils/calculateHeatMapBucketDimensions';
import {mergeMetricUnit} from 'sentry/views/dashboards/widgets/heatMapWidget/utils/mergeMetricUnit';
import {heatMapApiOptions} from 'sentry/views/explore/hooks/heatMapApiOptions';
import {useExploreQuerySpeed} from 'sentry/views/explore/hooks/useExploreQuerySpeed';
import type {SamplingMode} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {dateTimeAsHeatMapWindow} from 'sentry/views/explore/metrics/hooks/partitionHeatMapWindows';
import type {Visualize} from 'sentry/views/explore/queryParams/visualize';
import {setExploreAttributeBounds} from 'sentry/views/explore/utils/setExploreAttributeBounds';

import {
  getSpansHeatMapYAxis,
  isSpansHeatMap,
  SPANS_HEAT_MAP_PERCENTILES,
  SPANS_HEAT_MAP_Y_AXES,
  type SpansHeatMapYAxis,
} from './spansHeatMap';
import {
  OUTLIERS_OFF,
  useSpansHeatMapOutlierBounds,
  useSpansHeatMapOutlierCutoff,
  type OutlierCutoffOption,
  type SpansHeatMapOutlierBound,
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

export interface SpansHeatMapResult {
  data: HeatMapSeries | undefined;
  error: Error | null;
  isPending: boolean;
  outliers: SpansHeatMapOutlierBound & {
    /**
     * The cutoff that applies to this heat map. Off if the selected one has no
     * bounds here.
     */
    cutoff: OutlierCutoffOption;
  };
  percentiles: TimeSeries[] | undefined;
}

export type SpansHeatMapResults = Partial<Record<SpansHeatMapYAxis, SpansHeatMapResult>>;

/**
 * Fetches the heat maps of every visible heat map chart, by Y axis. Charts with
 * the same Y axis share a heat map.
 */
export function useSpansHeatMaps({
  enabled,
  query,
  samplingMode,
  visualizes,
  width,
}: UseSpansHeatMapsOptions): SpansHeatMapResults {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const {isReady: isQuerySpeedReady} = useExploreQuerySpeed();
  const [, , intervalOptions] = useChartInterval();
  const [selectedCutoff] = useSpansHeatMapOutlierCutoff();
  const canFetch = enabled && isQuerySpeedReady;

  const visibleHeatMaps = visualizes.filter(
    visualize => visualize.visible && isSpansHeatMap(visualize, organization)
  );
  const yAxes = SPANS_HEAT_MAP_Y_AXES.filter(yAxis =>
    visibleHeatMaps.some(visualize => getSpansHeatMapYAxis(visualize) === yAxis)
  );

  const bucketDimensions = calculateHeatMapBucketDimensions(
    selection,
    {width: width - PLOT_HORIZONTAL_INSET, height: PLOT_HEIGHT},
    intervalOptions.map(option => option.value)
  );

  const outlierBounds = useSpansHeatMapOutlierBounds({enabled: canFetch, query, yAxes});
  const outliers = outlierBounds.map(({bounds, isPending}) => ({
    bounds,
    isPending,
    cutoff:
      selectedCutoff === OUTLIERS_OFF || isPending || defined(bounds[selectedCutoff])
        ? selectedCutoff
        : OUTLIERS_OFF,
  }));

  // The endpoint takes one Y axis per request
  const heatMaps = useQueries({
    queries: yAxes.map((yAxis, i) => {
      const {bounds, cutoff, isPending} = outliers[i]!;
      const yBounds = cutoff === OUTLIERS_OFF ? undefined : bounds[cutoff];

      return {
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
        enabled: canFetch && !(cutoff !== OUTLIERS_OFF && isPending),
      };
    }),
  });

  const skipCache = useShouldSkipTimeseriesCache(DiscoverDatasets.SPANS);
  const percentiles = useFetchSpanTimeSeries(
    {
      skipCache,
      yAxis: yAxes.flatMap(yAxis =>
        SPANS_HEAT_MAP_PERCENTILES.map(aggregate => `${aggregate}(${yAxis})` as const)
      ),
      query,
      interval: bucketDimensions?.interval,
      sampling: samplingMode,
      enabled: canFetch && yAxes.length > 0 && defined(bucketDimensions),
    },
    'api.explore.spans-heatmap-percentiles'
  );

  return Object.fromEntries(
    yAxes.map((yAxis, i) => {
      const {data, error, isPending} = heatMaps[i]!;
      return [
        yAxis,
        {
          data,
          error,
          isPending,
          outliers: outliers[i]!,
          percentiles: percentiles.data?.timeSeries,
        },
      ];
    })
  );
}

// We don't return a unit right now, the only selectable columns are currently in millis.
function selectWithMillisecondUnit(response: ApiResponse<HeatMapSeries>) {
  return mergeMetricUnit(response.json, DurationUnit.MILLISECOND);
}
