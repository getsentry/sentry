import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import type {TimeSeries} from 'sentry/views/dashboards/widgets/common/types';

import type {CurrentAnomaly, EvaluationMinute} from './types';

export function getAnomaliesPath(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/anomalies/`);
}

export function getAnomalyPath(organizationSlug: string, groupKey: string) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/anomalies/${encodeURIComponent(groupKey)}/`
  );
}

export function findAnomaly(anomalies: CurrentAnomaly[], groupKey: string | undefined) {
  return anomalies.find(anomaly => anomaly.groupKey === groupKey);
}

const MINUTE_MS = 60_000;

export function minutesToTimeSeries(
  minutes: EvaluationMinute[],
  yAxis: string,
  pick: (minute: EvaluationMinute) => number | null
): TimeSeries {
  return {
    yAxis,
    meta: {interval: MINUTE_MS, valueType: 'number', valueUnit: null},
    values: minutes.map(minute => ({
      timestamp: new Date(minute.timestamp).getTime(),
      value: pick(minute),
    })),
  };
}

export function constantTimeSeries(
  minutes: EvaluationMinute[],
  yAxis: string,
  value: number
): TimeSeries {
  return minutesToTimeSeries(minutes, yAxis, () => value);
}

export interface HourBucket {
  count: number;
  timestamp: number;
}

/** Counts anomalies per hour of when their change started. */
export function bucketByStartHour(anomalies: CurrentAnomaly[]): TimeSeries {
  const hour = 3_600_000;
  const counts = new Map<number, number>();
  for (const anomaly of anomalies) {
    const started = new Date(anomaly.evidence.startedAt).getTime();
    if (Number.isNaN(started)) {
      continue;
    }
    const bucket = Math.floor(started / hour) * hour;
    counts.set(bucket, (counts.get(bucket) ?? 0) + 1);
  }
  if (counts.size === 0) {
    return {
      yAxis: 'anomalies',
      meta: {interval: hour, valueType: 'integer', valueUnit: null},
      values: [],
    };
  }
  const first = Math.min(...counts.keys());
  const last = Math.max(...counts.keys());
  const values: TimeSeries['values'] = [];
  for (let ts = first; ts <= last; ts += hour) {
    values.push({timestamp: ts, value: counts.get(ts) ?? 0});
  }
  return {
    yAxis: 'anomalies',
    meta: {interval: hour, valueType: 'integer', valueUnit: null},
    values,
  };
}
