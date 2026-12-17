import type {Bucket} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/anomalies';

export function AnomalyDetectionBucketFixture(params: Partial<Bucket> = {}): Bucket {
  return {
    timestamp: 1729796400000, // '2024-10-24T15:00:00-04:00'
    isAnomaly: false,
    yhatUpper: 10,
    ...params,
  };
}
