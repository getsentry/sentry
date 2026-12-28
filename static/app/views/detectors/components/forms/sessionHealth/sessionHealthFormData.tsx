import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import {t} from 'sentry/locale';
import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {
  SessionHealthDetector,
  SessionHealthDetectorConfig,
  SessionHealthDetectorUpdatePayload,
  SessionHealthMetric,
} from 'sentry/types/workflowEngine/detectors';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';

/**
 * The alert's kinds, as the form shows them:
 * - `threshold`: the rate past a number;
 * - `anomaly`: the rate's z-score against the week before;
 * - `slo`: an objective, alerting on the error budget.
 */
export type SessionHealthMode = 'threshold' | 'anomaly' | 'slo';

export interface SessionHealthFormData {
  alertOn: 'burn_rate' | 'budget_consumed';
  classifier: string;
  description: string | null;
  environment: string;
  groupBy: string;
  highThreshold: string;
  lowThreshold: string;
  markerId: string;
  metric: SessionHealthMetric;
  minSessions: string;
  mode: SessionHealthMode;
  name: string;
  /**
   * In percent: 99.5 for 99.5% healthy sessions, or 2 for a marker under 2%.
   */
  objective: string;
  owner: string;
  projectId: string;
  query: string;
  sloWindowDays: string;
  timeWindow: string;
  workflowIds: string[];
}

type FieldName = keyof SessionHealthFormData;

export const SESSION_HEALTH_FORM_FIELDS = {
  alertOn: 'alertOn',
  classifier: 'classifier',
  description: 'description',
  environment: 'environment',
  groupBy: 'groupBy',
  highThreshold: 'highThreshold',
  lowThreshold: 'lowThreshold',
  markerId: 'markerId',
  metric: 'metric',
  minSessions: 'minSessions',
  mode: 'mode',
  name: 'name',
  objective: 'objective',
  owner: 'owner',
  projectId: 'projectId',
  query: 'query',
  sloWindowDays: 'sloWindowDays',
  timeWindow: 'timeWindow',
  workflowIds: 'workflowIds',
} satisfies Record<FieldName, FieldName>;

/**
 * Burn-rate alerts per the SRE workbook: 14.4x over an hour spends 2% of a
 * 30-day budget, 6x over 6 hours 5%.
 */
export const DEFAULT_BURN_RATE_HIGH = '14.4';
export const DEFAULT_BURN_RATE_LOW = '6';

export const SESSION_HEALTH_DEFAULT_FORM_DATA: Partial<SessionHealthFormData> = {
  mode: 'threshold',
  metric: 'marker_rate',
  markerId: '',
  classifier: '',
  query: '',
  groupBy: '',
  timeWindow: '3600',
  minSessions: '20',
  highThreshold: '',
  lowThreshold: '',
  objective: '99.5',
  sloWindowDays: '28',
  alertOn: 'burn_rate',
};

export function useSessionHealthFormField<T extends FieldName>(
  name: T
): SessionHealthFormData[T] | undefined {
  return useFormField(name);
}

/**
 * Higher is better for these: their thresholds and objectives are floors.
 */
export function isGoodMetric(metric: SessionHealthMetric) {
  return metric === 'healthy_rate' || metric === 'crash_free_rate';
}

export function metricLabel(metric: SessionHealthMetric) {
  switch (metric) {
    case 'marker_rate':
      return t('Health marker rate');
    case 'healthy_rate':
      return t('Healthy sessions');
    case 'crash_free_rate':
      return t('Crash-free sessions');
    case 'classifier_rate':
      return t('Classifier rate');
    default:
      return metric;
  }
}

function toNumber(value: string | undefined): number | null {
  if (value === undefined || value.trim() === '') {
    return null;
  }
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

/**
 * The value the backend compares, from what the form shows: a rate threshold in
 * percent becomes a share; a z-score or burn rate stays as typed.
 */
function toComparison(value: number, mode: SessionHealthMode) {
  return mode === 'threshold' ? value / 100 : value;
}

function fromComparison(value: number, mode: SessionHealthMode) {
  return mode === 'threshold' ? Number((value * 100).toPrecision(10)) : value;
}

/**
 * The direction a value breaches in: a healthy rate under its threshold, every
 * other value over it.
 */
function breachType(mode: SessionHealthMode, metric: SessionHealthMetric) {
  if (mode === 'threshold' && isGoodMetric(metric)) {
    return {breach: DataConditionType.LESS, ok: DataConditionType.GREATER_OR_EQUAL};
  }
  return {breach: DataConditionType.GREATER, ok: DataConditionType.LESS_OR_EQUAL};
}

export function sessionHealthFormDataToEndpointPayload(
  data: SessionHealthFormData
): SessionHealthDetectorUpdatePayload {
  const mode = data.mode;
  const {breach, ok} = breachType(mode, data.metric);
  const high = toNumber(data.highThreshold);
  const low = toNumber(data.lowThreshold);
  const conditions: SessionHealthDetectorUpdatePayload['conditionGroup']['conditions'] =
    [];
  if (high !== null) {
    conditions.push({
      type: breach,
      comparison: toComparison(high, mode),
      conditionResult: DetectorPriorityLevel.HIGH,
    });
  }
  if (low !== null) {
    conditions.push({
      type: breach,
      comparison: toComparison(low, mode),
      conditionResult: DetectorPriorityLevel.MEDIUM,
    });
  }
  // Resolve once the value is back on the right side of the lowest bar.
  const resolveAt = low ?? high;
  if (resolveAt !== null) {
    conditions.push({
      type: ok,
      comparison: toComparison(resolveAt, mode),
      conditionResult: DetectorPriorityLevel.OK,
    });
  }

  const config: SessionHealthDetectorConfig = {
    kind: mode === 'slo' ? 'slo' : 'alert',
    metric: data.metric,
    query: data.query || undefined,
    groupBy: data.groupBy || null,
    environment: data.environment || null,
    timeWindow: toNumber(data.timeWindow) ?? 3600,
    minSessions: toNumber(data.minSessions) ?? 20,
  };
  if (data.metric === 'marker_rate') {
    config.markerId = data.markerId;
  }
  if (data.metric === 'classifier_rate') {
    config.classifier = data.classifier;
  }
  if (mode === 'slo') {
    config.objective = (toNumber(data.objective) ?? 0) / 100;
    config.sloWindowDays = toNumber(data.sloWindowDays) ?? 28;
    config.alertOn = data.alertOn;
  } else {
    config.detection = mode === 'anomaly' ? 'anomaly' : 'static';
  }

  return {
    name: data.name || t('New Session Health Monitor'),
    type: 'session_health',
    projectId: data.projectId,
    owner: data.owner || null,
    description: data.description || null,
    workflowIds: data.workflowIds || [],
    conditionGroup: {logicType: DataConditionGroupLogicType.ANY, conditions},
    config,
  };
}

export function detectorMode(config: SessionHealthDetectorConfig): SessionHealthMode {
  if (config.kind === 'slo') {
    return 'slo';
  }
  return config.detection === 'anomaly' ? 'anomaly' : 'threshold';
}

export function sessionHealthSavedDetectorToFormData(
  detector: SessionHealthDetector
): SessionHealthFormData {
  const {config} = detector;
  const mode = detectorMode(config);
  const conditions = detector.conditionGroup?.conditions ?? [];
  const threshold = (priority: DetectorPriorityLevel) => {
    const comparison = conditions.find(c => c.conditionResult === priority)?.comparison;
    return typeof comparison === 'number' ? String(fromComparison(comparison, mode)) : '';
  };
  return {
    name: detector.name,
    projectId: detector.projectId,
    owner: detector.owner ? `${detector.owner.type}:${detector.owner.id}` : '',
    description: detector.description || null,
    workflowIds: detector.workflowIds,
    environment: config.environment ?? '',
    mode,
    metric: config.metric,
    markerId: config.markerId ?? '',
    classifier: config.classifier ?? '',
    query: config.query ?? '',
    groupBy: config.groupBy ?? '',
    timeWindow: String(config.timeWindow ?? 3600),
    minSessions: String(config.minSessions ?? 20),
    highThreshold: threshold(DetectorPriorityLevel.HIGH),
    lowThreshold: threshold(DetectorPriorityLevel.MEDIUM),
    objective:
      config.objective === undefined
        ? '99.5'
        : String(Number((config.objective * 100).toPrecision(10))),
    sloWindowDays: String(config.sloWindowDays ?? 28),
    alertOn: config.alertOn ?? 'burn_rate',
  };
}

function windowLabel(seconds: number) {
  if (seconds % 86400 === 0) {
    return t('%sd', seconds / 86400);
  }
  if (seconds % 3600 === 0) {
    return t('%sh', seconds / 3600);
  }
  return t('%sm', Math.round(seconds / 60));
}

/**
 * One line for lists and embeds: what the monitor watches and when it fires,
 * e.g. "Health marker rate > 5% over 1h, by browser.name".
 */
export function describeSessionHealthDetector(
  detector: SessionHealthDetector,
  rateName?: string
) {
  const {config} = detector;
  const mode = detectorMode(config);
  const rate = rateName ?? metricLabel(config.metric);
  const by = config.groupBy ? t(', by %s', config.groupBy) : '';
  if (mode === 'slo') {
    const objective = formatPercentage(config.objective ?? 0, 3);
    const target = isGoodMetric(config.metric)
      ? t('%s ≥ %s', rate, objective)
      : t('%s ≤ %s', rate, objective);
    return t('SLO: %s over %sd%s', target, config.sloWindowDays ?? 28, by);
  }
  const conditions = detector.conditionGroup?.conditions ?? [];
  const high = conditions.find(c => c.conditionResult === DetectorPriorityLevel.HIGH);
  const comparison = typeof high?.comparison === 'number' ? high.comparison : null;
  const over = windowLabel(config.timeWindow ?? 3600);
  if (mode === 'anomaly') {
    return t('%s anomalous (z ≥ %s) over %s%s', rate, comparison ?? '?', over, by);
  }
  const sign = isGoodMetric(config.metric) ? '<' : '>';
  return t(
    '%s %s %s over %s%s',
    rate,
    sign,
    comparison === null ? '?' : formatPercentage(comparison, 3),
    over,
    by
  );
}
