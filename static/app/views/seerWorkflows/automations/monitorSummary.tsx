import {getDuration} from '@sentry/scraps/duration';
import {Text} from '@sentry/scraps/text';

import {TitleCell} from 'sentry/components/workflowEngine/gridCell/titleCell';
import {t, tn} from 'sentry/locale';
import {
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {
  MetricCondition,
  MetricDetector,
  SnubaQuery,
} from 'sentry/types/workflowEngine/detectors';
import {formatBytesBase2} from 'sentry/utils/bytes/formatBytesBase2';
import {aggregateOutputType, parseFunction} from 'sentry/utils/discover/fields';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {unreachable} from 'sentry/utils/unreachable';
import {useOrganization} from 'sentry/utils/useOrganization';
import {AlertRuleThresholdType} from 'sentry/views/alerts/rules/metric/types';
import {getDetectorDataset} from 'sentry/views/detectors/datasetConfig/getDetectorDataset';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {isAnomalyDetectionComparison} from 'sentry/views/detectors/utils/anomalyDetectionLabels';
import {isSessionPercentageOperation} from 'sentry/views/detectors/utils/metricDetectorSuffix';
import {percentThresholdAbsoluteToDelta} from 'sentry/views/detectors/utils/percentThreshold';

// `title` starts a sentence, `name` sits inside one
type Subject =
  | {kind: 'count'; name: string; quantity: (count: number) => string; title: string}
  | {kind: 'measure'; name: string; title: string};

type CountSubject = Extract<Subject, {kind: 'count'}>;

const COUNTED: Record<DetectorDataset, () => CountSubject> = {
  [DetectorDataset.ERRORS]: () => ({
    kind: 'count',
    title: t('Errors'),
    name: t('errors'),
    quantity: count => tn('%s error', '%s errors', count),
  }),
  [DetectorDataset.TRANSACTIONS]: () => ({
    kind: 'count',
    title: t('Transactions'),
    name: t('transactions'),
    quantity: count => tn('%s transaction', '%s transactions', count),
  }),
  [DetectorDataset.SPANS]: () => ({
    kind: 'count',
    title: t('Spans'),
    name: t('spans'),
    quantity: count => tn('%s span', '%s spans', count),
  }),
  [DetectorDataset.LOGS]: () => ({
    kind: 'count',
    title: t('Logs'),
    name: t('logs'),
    quantity: count => tn('%s log', '%s logs', count),
  }),
  [DetectorDataset.METRICS]: () => ({
    kind: 'count',
    title: t('Metrics'),
    name: t('metrics'),
    quantity: count => tn('%s metric', '%s metrics', count),
  }),
  [DetectorDataset.RELEASES]: () => ({
    kind: 'count',
    title: t('Sessions'),
    name: t('sessions'),
    quantity: count => tn('%s session', '%s sessions', count),
  }),
  [DetectorDataset.CLASSIFIERS]: () => ({
    kind: 'count',
    title: t('Conversations'),
    name: t('conversations'),
    quantity: count => tn('%s conversation', '%s conversations', count),
  }),
};

type AggregateContext = {args: string[]; dataset: DetectorDataset; query: string};

// Returns null for arguments it has no wording for
type DescribeAggregate = (context: AggregateContext) => Subject | null;

const DURATION_FIELDS = new Set(['span.duration', 'transaction.duration']);

function statistic(
  title: (field: string) => string,
  name: (field: string) => string
): DescribeAggregate {
  return function describe({args}) {
    const [field] = args;
    if (!field) {
      return null;
    }
    const label = DURATION_FIELDS.has(field) ? t('duration') : field;
    return {kind: 'measure', title: title(label), name: name(label)};
  };
}

function percentile(prefix: string) {
  const label = (field: string) => `${prefix} ${field}`;
  return statistic(label, label);
}

const maximum = statistic(
  field => t('Max %s', field),
  field => t('max %s', field)
);

function isTransactionQuery(query: string) {
  return new MutableSearch(query)
    .getFilterValues('is_transaction')
    .some(value => value === '1' || value === 'true');
}

const AGGREGATES: Record<string, DescribeAggregate> = {
  count: ({dataset, query}) =>
    dataset === DetectorDataset.SPANS && isTransactionQuery(query)
      ? COUNTED[DetectorDataset.TRANSACTIONS]()
      : COUNTED[dataset](),
  count_unique: ({args}) =>
    args[0] === 'user' || args[0] === 'tags[sentry:user]'
      ? {
          kind: 'count',
          title: t('Affected users'),
          name: t('affected users'),
          quantity: count => tn('%s affected user', '%s affected users', count),
        }
      : null,
  p50: percentile('p50'),
  p75: percentile('p75'),
  p90: percentile('p90'),
  p95: percentile('p95'),
  p99: percentile('p99'),
  p100: maximum,
  max: maximum,
  min: statistic(
    field => t('Min %s', field),
    field => t('min %s', field)
  ),
  avg: statistic(
    field => t('Average %s', field),
    field => t('average %s', field)
  ),
  failure_rate: () => ({
    kind: 'measure',
    title: t('Failure rate'),
    name: t('failure rate'),
  }),
  crash_free_rate: ({args}) =>
    args[0] === 'user'
      ? {
          kind: 'measure',
          title: t('Crash-free user rate'),
          name: t('crash-free user rate'),
        }
      : {kind: 'measure', title: t('Crash-free rate'), name: t('crash-free rate')},
  apdex: () => ({kind: 'measure', title: t('Apdex'), name: t('Apdex')}),
};

function describeSubject(snubaQuery: SnubaQuery): Subject {
  const {aggregate} = snubaQuery;
  const parsed = parseFunction(aggregate);
  const describe =
    parsed && Object.hasOwn(AGGREGATES, parsed.name)
      ? AGGREGATES[parsed.name]
      : undefined;
  const subject = describe?.({
    args: parsed?.arguments ?? [],
    dataset: getDetectorDataset(snubaQuery.dataset, snubaQuery.eventTypes),
    query: snubaQuery.query,
  });
  // An aggregate with no wording is shown as written, which is never wrong
  return subject ?? {kind: 'measure', title: aggregate, name: aggregate};
}

const PERIOD_UNITS: Array<[seconds: number, format: (count: number) => string]> = [
  [604800, count => tn('%s week', '%s weeks', count)],
  [86400, count => tn('%s day', '%s days', count)],
  [3600, count => tn('%s hour', '%s hours', count)],
  [60, count => tn('%s minute', '%s minutes', count)],
];

// Uses the largest unit that divides evenly. getDuration rounds, so 30 days reads "4 weeks"
function formatPeriod(seconds: number) {
  for (const [size, format] of PERIOD_UNITS) {
    if (seconds % size === 0) {
      return format(seconds / size);
    }
  }
  return tn('%s second', '%s seconds', seconds);
}

// getDuration rounds to whole units by default, which turns 1500ms into "2s"
function formatDuration(milliseconds: number) {
  const format = (precision: number) =>
    getDuration(milliseconds / 1000, {precision, style: 'short'});
  const exact = format(2);
  return (
    [0, 1].map(format).find(label => parseFloat(label) === parseFloat(exact)) ?? exact
  );
}

function formatThreshold(aggregate: string, value: number) {
  const outputType = aggregateOutputType(aggregate);
  switch (outputType) {
    case 'duration':
    case 'date':
      return formatDuration(value);
    case 'percentage':
      // Session rates are stored as 5 for 5%, the rest as 0.05
      return isSessionPercentageOperation(aggregate)
        ? `${value}%`
        : formatPercentage(value);
    case 'size':
      return formatBytesBase2(value);
    case 'rate':
      return t('%s/s', value.toLocaleString());
    case 'integer':
    case 'number':
    case 'score':
    case 'string':
      return value.toLocaleString();
    default:
      unreachable(outputType);
      return String(value);
  }
}

type Comparison = 'above' | 'atLeast' | 'atMost' | 'below';

function getComparison(type: DataConditionType): Comparison | null {
  switch (type) {
    case DataConditionType.GREATER:
      return 'above';
    case DataConditionType.GREATER_OR_EQUAL:
      return 'atLeast';
    case DataConditionType.LESS:
      return 'below';
    case DataConditionType.LESS_OR_EQUAL:
      return 'atMost';
    default:
      return null;
  }
}

const COUNT_SENTENCES: Record<Comparison, (quantity: string, period: string) => string> =
  {
    above: (quantity, period) => t('More than %s in %s', quantity, period),
    atLeast: (quantity, period) => t('At least %s in %s', quantity, period),
    below: (quantity, period) => t('Fewer than %s in %s', quantity, period),
    atMost: (quantity, period) => t('At most %s in %s', quantity, period),
  };

const MEASURE_SENTENCES: Record<
  Comparison,
  (title: string, value: string, period: string) => string
> = {
  above: (title, value, period) => t('%s above %s over %s', title, value, period),
  atLeast: (title, value, period) => t('%s at or above %s over %s', title, value, period),
  below: (title, value, period) => t('%s below %s over %s', title, value, period),
  atMost: (title, value, period) => t('%s at or below %s over %s', title, value, period),
};

function describeStatic(
  subject: Subject,
  condition: MetricCondition,
  snubaQuery: SnubaQuery
) {
  const comparison = getComparison(condition.type);
  if (!comparison || typeof condition.comparison !== 'number') {
    return null;
  }
  const period = formatPeriod(snubaQuery.timeWindow);
  switch (subject.kind) {
    case 'count':
      return COUNT_SENTENCES[comparison](subject.quantity(condition.comparison), period);
    case 'measure':
      return MEASURE_SENTENCES[comparison](
        subject.title,
        formatThreshold(snubaQuery.aggregate, condition.comparison),
        period
      );
    default:
      unreachable(subject);
      return null;
  }
}

function describePercentChange(
  subject: Subject,
  condition: MetricCondition,
  comparisonDelta: number
) {
  if (typeof condition.comparison !== 'number') {
    return null;
  }
  // The subtraction leaves float noise, such as 0.09999999999999432 for 100.1
  const percent = percentThresholdAbsoluteToDelta(condition.comparison).toLocaleString(
    undefined,
    {maximumFractionDigits: 2}
  );
  const earlier = formatPeriod(comparisonDelta);
  return condition.comparison >= 100
    ? t('%s up %s%% from %s earlier', subject.title, percent, earlier)
    : t('%s down %s%% from %s earlier', subject.title, percent, earlier);
}

function describeAnomaly(subject: Subject, condition: MetricCondition) {
  if (!isAnomalyDetectionComparison(condition.comparison)) {
    return null;
  }
  const {thresholdType} = condition.comparison;
  switch (thresholdType) {
    case AlertRuleThresholdType.ABOVE:
      return t('Unusual spike in %s', subject.name);
    case AlertRuleThresholdType.BELOW:
      return t('Unusual drop in %s', subject.name);
    case AlertRuleThresholdType.ABOVE_AND_BELOW:
      return t('Unusual change in %s', subject.name);
    default:
      unreachable(thresholdType);
      return null;
  }
}

// The lowest priority fires first, which is when the automation runs
function firstTrigger(conditions: MetricCondition[]) {
  return conditions
    .filter(
      condition =>
        condition.conditionResult !== undefined &&
        condition.conditionResult !== DetectorPriorityLevel.OK
    )
    .toSorted((a, b) => Number(a.conditionResult) - Number(b.conditionResult))[0];
}

function describeTrigger(monitor: MetricDetector) {
  const {snubaQuery} = monitor.dataSources[0].queryObj;
  const condition = firstTrigger(monitor.conditionGroup?.conditions ?? []);
  if (!condition) {
    return null;
  }
  const subject = describeSubject(snubaQuery);
  const {config} = monitor;
  switch (config.detectionType) {
    case 'static':
      return describeStatic(subject, condition, snubaQuery);
    case 'percent':
      return describePercentChange(subject, condition, config.comparisonDelta);
    case 'dynamic':
      return describeAnomaly(subject, condition);
    default:
      unreachable(config);
      return null;
  }
}

export function MonitorSummary({monitor}: {monitor: MetricDetector}) {
  const organization = useOrganization();
  const trigger = describeTrigger(monitor);
  const {environment} = monitor.dataSources[0].queryObj.snubaQuery;

  return (
    <TitleCell
      name={monitor.name}
      link={makeMonitorDetailsPathname(organization.slug, monitor.id)}
      disabled={!monitor.enabled}
      openInNewTab
      details={
        trigger && (
          <Text size="sm" variant="muted" ellipsis>
            {environment
              ? t('%(trigger)s in %(environment)s', {trigger, environment})
              : trigger}
          </Text>
        )
      }
    />
  );
}
