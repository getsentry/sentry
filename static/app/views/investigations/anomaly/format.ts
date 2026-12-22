import {getDuration} from '@sentry/scraps/duration';

import {t} from 'sentry/locale';

import type {Anomaly} from './types';

const number = new Intl.NumberFormat(undefined, {maximumSignificantDigits: 3});
const percent = new Intl.NumberFormat(undefined, {
  style: 'percent',
  maximumSignificantDigits: 3,
});

export function formatValue(metric: string | null, value: number) {
  switch (metric) {
    case 'p95':
      return getDuration(value / 1000, {
        style: 'short',
        precision:
          (value > 0 && value < 1) || (value >= 1000 && value % 1000 !== 0) ? 2 : 0,
      });
    case 'failure_rate':
    case 'failed/req':
      return percent.format(value);
    case 'errors/req':
      return t('%s errors/request', number.format(value));
    default:
      return number.format(value);
  }
}

export function seriesName({
  signal,
  dimensionValue,
  metric,
}: Pick<Anomaly['evidence'], 'signal' | 'dimensionValue' | 'metric'>) {
  if (metric === 'failure_rate' && dimensionValue) {
    return t('Failure rate for %s', dimensionValue);
  }
  switch (signal) {
    case 'outbound_http':
      return dimensionValue ? t('Calls to %s', dimensionValue) : t('Outbound requests');
    case 'outbound_db':
      return dimensionValue ? t('%s database', dimensionValue) : t('Database queries');
    case 'endpoints':
      return dimensionValue || t('Endpoint requests');
    case 'new_issue':
      return dimensionValue ? t('New issue #%s', dimensionValue) : t('New issue');
    case 'errors_by_release':
      return dimensionValue ? t('Errors in %s', dimensionValue) : t('Errors by release');
    case 'errors':
      return metric === 'users' ? t('Affected users') : t('Errors');
    case 'error_rate':
      return t('Errors per request');
    case 'failed_rate':
      return t('Failure rate');
    case 'failed_requests':
      return t('Failed requests');
    case 'requests':
      return t('Request volume');
    default:
      return dimensionValue || signal || t('Anomaly');
  }
}

export function changeLabel({
  metric,
  changeType,
  actual,
  expected,
}: Pick<Anomaly['evidence'], 'metric' | 'changeType' | 'actual' | 'expected'>) {
  if (changeType === 'new_failure_mode') {
    return t('New failure');
  }
  if (actual !== null && expected !== null && expected > 0) {
    if (actual < expected) {
      return t('%s lower', percent.format(1 - actual / expected));
    }
    if (actual > expected) {
      const ratio = number.format(actual / expected);
      return metric === 'p95' ? t('%s× slower', ratio) : t('%s× higher', ratio);
    }
  }
  switch (changeType) {
    case 'slowdown':
      return t('Slowdown');
    case 'drop':
      return t('Drop');
    case 'spike':
      return t('Spike');
    case 'silence':
      return t('No traffic');
    default:
      return t('Unexpected change');
  }
}

export function comparison({actual, expected, metric, signal}: Anomaly['evidence']) {
  if (actual === null) {
    return null;
  }
  const value = formatValue(metric, actual);
  if (expected === null) {
    return value;
  }
  // For new issues the detector stores an impact threshold, not a predicted value.
  return signal === 'new_issue'
    ? t('%s affected users vs %s threshold', value, formatValue(metric, expected))
    : t('%s vs %s expected', value, formatValue(metric, expected));
}

const TITLES: Record<string, string> = {
  error_rate: t('Error rate increased'),
  failed_rate: t('More requests failed'),
  requests: t('Request volume dropped'),
  endpoints: t('Endpoint latency increased'),
  outbound_db: t('Database latency increased'),
  outbound_http: t('Outbound request latency increased'),
  new_issue: t('New issue affecting users'),
};

export function anomalyTitle(
  evidence: Pick<Anomaly['evidence'], 'signal' | 'dimensionValue' | 'metric'>,
  title?: string
) {
  const base = title || TITLES[evidence.signal ?? ''] || seriesName(evidence);
  return evidence.dimensionValue ? `${base} · ${evidence.dimensionValue}` : base;
}

/** One line: what changed, how much, and where. */
export function describeEvidence(evidence: Anomaly['evidence'], environment: string) {
  const values = comparison(evidence);
  return [
    `${seriesName(evidence)}: ${changeLabel(evidence)}${values ? ` (${values})` : ''}`,
    environment,
  ]
    .filter(Boolean)
    .join(' · ');
}
