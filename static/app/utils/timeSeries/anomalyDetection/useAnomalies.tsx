import {useMemo} from 'react';
import {useQuery} from '@tanstack/react-query';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useFetchEventsTimeSeries} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {AnomalyType, type Anomaly} from 'sentry/views/alerts/types';
import {isAPlottableTimeSeriesValueType} from 'sentry/views/dashboards/widgets/common/typePredicates';
import type {
  TimeSeries,
  TimeSeriesItem,
} from 'sentry/views/dashboards/widgets/common/types';
import {formatTimeSeriesName} from 'sentry/views/dashboards/widgets/timeSeriesWidget/formatters/formatTimeSeriesName';
import {Anomalies} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/anomalies';
import {FALLBACK_TYPE} from 'sentry/views/dashboards/widgets/timeSeriesWidget/settings';

import {SEER_MIN_HISTORY_MINUTES, type AnomalyWindow} from './getAnomalyWindow';

// Currently hardcoding the config so users don't have to choose. Only spikes
// are flagged, since the chart only draws the top of the expected range.
const SEER_CONFIG = {
  direction: 'up',
  expected_seasonality: 'auto',
  sensitivity: 'medium',
} as const;

const ANOMALIES_NAME = '__anomalies__';

/**
 * An anomaly with Prophet's expected range for its bucket. Seer flags anomalies
 * with other scores too, so a value outside the range isn't always an anomaly.
 *
 * Currently, yhat_lower is unused but in the future can be used to flag dips.
 */
export type AnomalyWithBounds = Anomaly & {
  yhat_lower?: number | null;
  yhat_upper?: number | null;
};

/**
 * A bucket's start in seconds, and its value
 */
export type AnomalyDataPoint = [timestamp: number, {count: number}];

/**
 * Whether the history reaches far enough back for Seer. Buckets outside the
 * org's retention were already dropped, so this is the history that's kept.
 */
export function hasEnoughHistory(
  historicalData: AnomalyDataPoint[],
  currentData: AnomalyDataPoint[]
): boolean {
  const historyStart = historicalData[0]?.[0];
  const chartStart = currentData[0]?.[0];
  if (historyStart === undefined || chartStart === undefined) {
    return false;
  }
  return (chartStart - historyStart) / 60 >= SEER_MIN_HISTORY_MINUTES;
}

/**
 * Converts list of TimeSeriesItem to a list of AnomalyDataPoint.
 */
function toDataPoints(items: TimeSeriesItem[]): AnomalyDataPoint[] {
  return items.map(item => [item.timestamp / 1000, {count: item.value ?? 0}]);
}

/**
 * Combines and maps the history and the chart data for the detection API.
 * Drops incomplete buckets and history that overlaps the chart.
 */
export function getAnomalyDataPoints(
  history: TimeSeries | undefined,
  chart: TimeSeries | undefined
): {currentData: AnomalyDataPoint[]; historicalData: AnomalyDataPoint[]} {
  const now = Date.now();
  const chartItems = (chart?.values ?? []).filter(
    item => !item.incomplete && item.timestamp < now
  );
  const chartStart = chartItems[0]?.timestamp ?? Infinity;
  const historyItems = (history?.values ?? []).filter(
    item => !item.incomplete && item.timestamp < chartStart
  );

  return {
    historicalData: toDataPoints(historyItems),
    currentData: toDataPoints(chartItems),
  };
}

interface UseAnomaliesOptions {
  /**
   * The chart's own series. Pass it once the chart's final result has loaded.
   */
  chartTimeSeries: TimeSeries | undefined;
  dataset: DiscoverDatasets;
  referrer: string;
  /**
   * The options the chart's series was fetched with.
   */
  request: Parameters<typeof useFetchEventsTimeSeries>[1];
  /**
   * From `getAnomalyWindow`, or `null` when anomalies are off or can't run.
   * Callers gate this on the anomaly detection feature flags.
   */
  window: AnomalyWindow | null;
}

/**
 * The endpoint only takes a single project, so pick one from the selection.
 */
function getProjectId(selected: readonly number[], projects: Project[]): string | null {
  const id = selected.find(projectId => projectId !== ALL_ACCESS_PROJECTS);
  if (id !== undefined) {
    return String(id);
  }
  return (projects.find(project => project.isMember) ?? projects[0])?.id ?? null;
}

/**
 * Fetches history and detects anomalies on any timeseries chart.
 */
export function useAnomalies({
  chartTimeSeries,
  dataset,
  referrer,
  request,
  window: anomalyWindow,
}: UseAnomaliesOptions) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {selection: globalSelection} = usePageFilters();
  const selection = request.pageFilters ?? globalSelection;

  const historyStart = anomalyWindow?.historyRange.start ?? null;
  const historyEnd = anomalyWindow?.historyRange.end ?? null;
  const pageFilters = useMemo(
    () => ({
      ...selection,
      datetime: {period: null, start: historyStart, end: historyEnd, utc: true},
    }),
    [historyEnd, historyStart, selection]
  );

  // Fetch timeseries history data
  const historyResult = useFetchEventsTimeSeries(
    dataset,
    {
      ...request,
      interval: anomalyWindow ? `${anomalyWindow.intervalMinutes}m` : undefined,
      pageFilters,
      queryOptions: {
        enabled: anomalyWindow !== null && chartTimeSeries !== undefined,
        staleTime: Infinity,
      },
    },
    `${referrer}-anomaly-detection-history`
  );

  const {historicalData, currentData} = useMemo(
    () => getAnomalyDataPoints(historyResult.data?.timeSeries[0], chartTimeSeries),
    [historyResult.data, chartTimeSeries]
  );

  const enoughHistory = hasEnoughHistory(historicalData, currentData);
  // The history came back, but retention cut it too short for Seer
  const historyOutsideRetention =
    anomalyWindow !== null &&
    chartTimeSeries !== undefined &&
    historyResult.isSuccess &&
    !enoughHistory;

  const projectId = getProjectId(selection.projects, projects);
  // Only built once there's enough data to send. The endpoint rejects empty data.
  const payload =
    anomalyWindow && projectId && enoughHistory
      ? {
          organization_id: organization.id,
          project_id: projectId,
          config: {...SEER_CONFIG, time_period: anomalyWindow.intervalMinutes},
          current_data: currentData,
          historical_data: historicalData,
          include_bounds: true,
        }
      : null;

  // Perform the anomaly detection request
  const anomaliesResult = useQuery({
    ...apiOptions.as<AnomalyWithBounds[]>()(
      '/organizations/$organizationIdOrSlug/events/anomalies/',
      {
        path: {organizationIdOrSlug: organization.slug},
        method: 'POST',
        data: payload ?? undefined,
        staleTime: Infinity,
      }
    ),
    retry: false,
    enabled: payload !== null,
  });

  // Builds what to plot on the timeseries chart
  const intervalMinutes = anomalyWindow?.intervalMinutes;
  const dataType = chartTimeSeries?.meta.valueType;
  const seriesName = chartTimeSeries ? formatTimeSeriesName(chartTimeSeries) : undefined;
  const anomalies = useMemo(() => {
    if (!anomaliesResult.data || !intervalMinutes || !seriesName) {
      return;
    }
    return new Anomalies(
      anomaliesResult.data.map(anomaly => ({
        timestamp: anomaly.timestamp * 1000,
        isAnomaly:
          anomaly.anomaly.anomaly_type === AnomalyType.HIGH_CONFIDENCE ||
          anomaly.anomaly.anomaly_type === AnomalyType.LOW_CONFIDENCE,
        yhatUpper: anomaly.yhat_upper,
      })),
      {
        name: ANOMALIES_NAME,
        seriesName,
        // The bounds are values of the chart's series, so they share its type
        dataType:
          dataType && isAPlottableTimeSeriesValueType(dataType)
            ? dataType
            : FALLBACK_TYPE,
        interval: intervalMinutes * 60_000,
      }
    );
  }, [anomaliesResult.data, intervalMinutes, dataType, seriesName]);

  return {
    anomalies,
    historyOutsideRetention,
    isLoading: historyResult.isLoading || anomaliesResult.isLoading,
  };
}
