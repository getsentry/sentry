import {getDuration} from '@sentry/scraps/duration';
import {Text} from '@sentry/scraps/text';

import {TitleCell} from 'sentry/components/workflowEngine/gridCell/titleCell';
import {t} from 'sentry/locale';
import {
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {
  MetricCondition,
  MetricDetector,
} from 'sentry/types/workflowEngine/detectors';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {useOrganization} from 'sentry/utils/useOrganization';
import {AlertRuleThresholdType, Dataset} from 'sentry/views/alerts/rules/metric/types';
import {getDetectorDataset} from 'sentry/views/detectors/datasetConfig/getDetectorDataset';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {isAnomalyDetectionComparison} from 'sentry/views/detectors/utils/anomalyDetectionLabels';
import {isSessionPercentageOperation} from 'sentry/views/detectors/utils/metricDetectorSuffix';
import {percentThresholdAbsoluteToDelta} from 'sentry/views/detectors/utils/percentThreshold';

type Metric =
  | {kind: 'count'; noun: string}
  | {format: (value: number) => string; kind: 'value'; label: string};

const PERCENTILES: Record<string, string> = {
  p50: 'p50',
  p75: 'p75',
  p90: 'p90',
  p95: 'p95',
  p99: 'p99',
  p100: 'max',
  avg: 'average',
  max: 'max',
  min: 'min',
};

function countNoun(dataset: DetectorDataset, query: string) {
  switch (dataset) {
    case DetectorDataset.ERRORS:
      return t('errors');
    case DetectorDataset.TRANSACTIONS:
      return t('transactions');
    case DetectorDataset.SPANS:
      return /is_transaction:(1|true)/.test(query) ? t('transactions') : t('spans');
    case DetectorDataset.LOGS:
      return t('logs');
    case DetectorDataset.RELEASES:
      return t('sessions');
    case DetectorDataset.CLASSIFIERS:
      return t('conversations');
    default:
      return t('events');
  }
}

function formatDurationMs(value: number) {
  return getDuration(value / 1000, {style: 'short'});
}

function describeMetric(aggregate: string, dataset: DetectorDataset, query: string) {
  const match = aggregate.match(/^(\w+)\((.*)\)$/);
  const fn = match?.[1] ?? aggregate;
  const arg = match?.[2] ?? '';

  if (fn === 'count') {
    return {kind: 'count', noun: countNoun(dataset, query)} satisfies Metric;
  }
  if (fn === 'count_unique' && arg.includes('user')) {
    return {kind: 'count', noun: t('affected users')} satisfies Metric;
  }
  if (fn in PERCENTILES) {
    const isDuration = /duration/.test(arg);
    const field = isDuration ? t('duration') : arg;
    return {
      kind: 'value',
      label: `${PERCENTILES[fn]} ${field}`,
      format: isDuration ? formatDurationMs : formatAbbreviatedNumber,
    } satisfies Metric;
  }
  if (fn === 'failure_rate') {
    return {
      kind: 'value',
      label: t('failure rate'),
      format: value => `${Math.round(value * 1000) / 10}%`,
    } satisfies Metric;
  }
  if (fn.startsWith('crash_free_rate')) {
    const isPercent = isSessionPercentageOperation(aggregate);
    return {
      kind: 'value',
      label: arg.includes('user') ? t('crash-free user rate') : t('crash-free rate'),
      format: value => `${isPercent ? value : value * 100}%`,
    } satisfies Metric;
  }
  if (fn === 'apdex') {
    return {kind: 'value', label: t('Apdex'), format: String} satisfies Metric;
  }
  return {
    kind: 'value',
    label: aggregate,
    format: formatAbbreviatedNumber,
  } satisfies Metric;
}

function isAbove(condition: MetricCondition) {
  return (
    condition.type === DataConditionType.GREATER ||
    condition.type === DataConditionType.GREATER_OR_EQUAL
  );
}

function firstTrigger(conditions: MetricCondition[]) {
  return conditions
    .filter(
      condition =>
        condition.conditionResult !== undefined &&
        condition.conditionResult !== DetectorPriorityLevel.OK
    )
    .sort((a, b) => Number(a.conditionResult) - Number(b.conditionResult))[0];
}

function capitalize(text: string) {
  if (/^p\d/.test(text)) {
    return text;
  }
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function describeMonitorTrigger(monitor: MetricDetector): string | null {
  const snubaQuery = monitor.dataSources[0]?.queryObj?.snubaQuery;
  if (!snubaQuery) {
    return null;
  }
  const dataset = getDetectorDataset(
    snubaQuery.dataset ?? Dataset.ERRORS,
    snubaQuery.eventTypes ?? []
  );
  const metric = describeMetric(snubaQuery.aggregate, dataset, snubaQuery.query);
  const subject = metric.kind === 'count' ? metric.noun : metric.label;
  const timeWindow = getDuration(snubaQuery.timeWindow);
  const condition = firstTrigger(monitor.conditionGroup?.conditions ?? []);
  if (!condition) {
    return null;
  }

  if (monitor.config.detectionType === 'dynamic') {
    if (isAnomalyDetectionComparison(condition.comparison)) {
      switch (condition.comparison.thresholdType) {
        case AlertRuleThresholdType.ABOVE:
          return t('Unusual spike in %s', subject);
        case AlertRuleThresholdType.BELOW:
          return t('Unusual drop in %s', subject);
        default:
          return t('Unusual change in %s', subject);
      }
    }
    return t('Unusual change in %s', subject);
  }

  if (typeof condition.comparison !== 'number') {
    return null;
  }

  if (monitor.config.detectionType === 'percent') {
    const delta = Math.abs(percentThresholdAbsoluteToDelta(condition.comparison));
    const previous = getDuration(monitor.config.comparisonDelta ?? 3600).replace(
      /^1 /,
      ''
    );
    return condition.comparison >= 100
      ? t('%s up %s%% from the previous %s', capitalize(subject), delta, previous)
      : t('%s down %s%% from the previous %s', capitalize(subject), delta, previous);
  }

  if (metric.kind === 'count') {
    const amount = condition.comparison.toLocaleString();
    const noun = condition.comparison === 1 ? metric.noun.replace(/s$/, '') : metric.noun;
    return isAbove(condition)
      ? t('More than %s %s in %s', amount, noun, timeWindow)
      : t('Fewer than %s %s in %s', amount, noun, timeWindow);
  }

  const value = metric.format(condition.comparison);
  return isAbove(condition)
    ? t('%s above %s over %s', capitalize(metric.label), value, timeWindow)
    : t('%s below %s over %s', capitalize(metric.label), value, timeWindow);
}

export function MonitorSummary({monitor}: {monitor: MetricDetector}) {
  const organization = useOrganization();
  const environment = monitor.dataSources[0]?.queryObj?.snubaQuery.environment;
  let trigger: string | null = null;
  try {
    trigger = describeMonitorTrigger(monitor);
  } catch {
    trigger = null;
  }

  return (
    <TitleCell
      name={monitor.name}
      link={makeMonitorDetailsPathname(organization.slug, monitor.id)}
      disabled={!monitor.enabled}
      openInNewTab
      details={
        trigger && (
          <Text size="sm" variant="muted" ellipsis>
            {environment ? t('%s in %s', trigger, environment) : trigger}
          </Text>
        )
      }
    />
  );
}
