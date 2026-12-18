import {useMemo} from 'react';
import {useTheme} from '@emotion/react';
import {useQuery} from '@tanstack/react-query';
import type {LineSeriesOption} from 'echarts';

import type {Series} from 'sentry/types/echarts';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  createAnomalyThresholdSeries,
  shiftAnomalyThresholdsToBucketEnd,
  type AnomalyThresholdDataPoint,
} from 'sentry/views/detectors/utils/anomalyThresholdSeries';

interface AnomalyThresholdDataResponse {
  data: AnomalyThresholdDataPoint[];
}

interface UseMetricDetectorAnomalyThresholdsProps {
  detectorId: string;
  bucketEndIntervalSeconds?: number;
  detectionType?: string;
  endTimestamp?: number;
  series?: Series[];
  startTimestamp?: number;
}

interface UseMetricDetectorAnomalyThresholdsResult {
  anomalyThresholdSeries: LineSeriesOption[];
  error: Error | null;
  isLoading: boolean;
}

/**
 * Fetches anomaly detection threshold data and transforms it into chart series
 */
export function useMetricDetectorAnomalyThresholds({
  detectorId,
  detectionType,
  startTimestamp,
  endTimestamp,
  series = [],
  bucketEndIntervalSeconds = 0,
}: UseMetricDetectorAnomalyThresholdsProps): UseMetricDetectorAnomalyThresholdsResult {
  const organization = useOrganization();
  const theme = useTheme();

  const isAnomalyDetection = detectionType === 'dynamic';

  const {
    data: anomalyData,
    isLoading,
    error,
  } = useQuery({
    ...apiOptions.as<AnomalyThresholdDataResponse>()(
      '/organizations/$organizationIdOrSlug/detectors/$detectorId/anomaly-data/',
      {
        path: {organizationIdOrSlug: organization.slug, detectorId},
        query: {start: startTimestamp, end: endTimestamp},
        staleTime: 0,
      }
    ),
    enabled: isAnomalyDetection && Boolean(detectorId && startTimestamp && endTimestamp),
  });

  const anomalyThresholdSeries = useMemo(
    () =>
      createAnomalyThresholdSeries({
        anomalyThresholds: shiftAnomalyThresholdsToBucketEnd(
          anomalyData?.data ?? [],
          bucketEndIntervalSeconds
        ),
        series,
        theme,
      }),
    [anomalyData, series, bucketEndIntervalSeconds, theme]
  );

  return {anomalyThresholdSeries, isLoading, error};
}
