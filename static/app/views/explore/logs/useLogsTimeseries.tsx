import {useCallback} from 'react';

import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {determineSeriesSampleCountAndIsSampled} from 'sentry/utils/timeSeries/determineSeriesSampleCount';
import {useShouldSkipTimeseriesCache} from 'sentry/utils/timeSeries/useShouldSkipTimeseriesCache';
import {useExploreQuerySpeed} from 'sentry/views/explore/hooks/useExploreQuerySpeed';
import {
  useProgressiveQuery,
  type RPCQueryExtras,
} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {
  useQueryParamsTopEventsLimit,
  useQueryParamsVisualizes,
} from 'sentry/views/explore/queryParams/context';
import {computeVisualizeSampleTotals} from 'sentry/views/explore/utils';
import {useSortedTimeSeries} from 'sentry/views/insights/common/queries/useSortedTimeSeries';

import type {UseInfiniteLogsQueryResult} from './useLogsQuery';
import {useLogsTimeseriesRequest} from './useLogsTimeseriesRequest';
import {useStreamingTimeseriesResult} from './useStreamingTimeseriesResult';

interface UseLogsTimeseriesImplOptions {
  enabled: boolean;
  timeseriesIngestDelay: bigint;
  queryExtras?: RPCQueryExtras;
}

interface UseLogsTimeseriesOptions extends UseLogsTimeseriesImplOptions {
  tableData: UseInfiniteLogsQueryResult;
}

export function useLogsTimeseries({
  enabled,
  timeseriesIngestDelay,
  tableData,
}: UseLogsTimeseriesOptions) {
  const visualizes = useQueryParamsVisualizes();
  const topEventsLimit = useQueryParamsTopEventsLimit();
  const {isReady: querySpeedReady, samplingMode} = useExploreQuerySpeed();

  const isTopN = !!topEventsLimit;

  const canTriggerHighAccuracy = useCallback(
    (result: ReturnType<typeof useLogsTimeseriesImpl>['result']) => {
      const hasData = computeVisualizeSampleTotals(
        visualizes.map(visualize => visualize.yAxis),
        result.data,
        isTopN
      ).some(total => total > 0);

      if (hasData) {
        return false;
      }

      return visualizes.some(visualize => {
        const dedupedYAxes = [visualize.yAxis];
        const series = dedupedYAxes.flatMap(yAxis => result.data[yAxis]).filter(defined);
        const {dataScanned} = determineSeriesSampleCountAndIsSampled(series, isTopN);
        return dataScanned === 'partial';
      });
    },
    [visualizes, isTopN]
  );

  const timeseriesResult = useProgressiveQuery<typeof useLogsTimeseriesImpl>({
    queryHookImplementation: useLogsTimeseriesImpl, // oxlint-disable-line react/hooks -- useProgressiveQuery takes the query hook as a value and calls it per accuracy tier.
    queryHookArgs: {enabled: enabled && querySpeedReady, timeseriesIngestDelay},
    queryOptions: {canTriggerHighAccuracy, samplingMode},
  });

  return useStreamingTimeseriesResult(
    tableData,
    timeseriesResult.result,
    timeseriesIngestDelay
  );
}

function useLogsTimeseriesImpl({
  enabled,
  queryExtras,
  timeseriesIngestDelay,
}: UseLogsTimeseriesImplOptions) {
  const request = useLogsTimeseriesRequest({enabled, queryExtras, timeseriesIngestDelay});

  const skipCache = useShouldSkipTimeseriesCache(DiscoverDatasets.OURLOGS);
  const timeseriesResult = useSortedTimeSeries(
    {...request, skipCache},
    'api.explore.ourlogs-timeseries',
    DiscoverDatasets.OURLOGS
  );

  return {result: timeseriesResult};
}
