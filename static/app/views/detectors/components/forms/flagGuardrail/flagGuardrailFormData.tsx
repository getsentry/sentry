import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import {t} from 'sentry/locale';
import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {
  FlagGuardrailDetector,
  FlagGuardrailDetectorConfig,
  FlagGuardrailDetectorUpdatePayload,
} from 'sentry/types/workflowEngine/detectors';

export interface FlagGuardrailFormData {
  cohorts: string[];
  control: string;
  description: string | null;
  environment: string;
  flag: string;
  /**
   * In points: 10 for flag-on sessions 10 points worse than flag-off ones.
   */
  highThreshold: string;
  lowThreshold: string;
  markerId: string;
  metric: FlagGuardrailDetectorConfig['metric'];
  minSessions: string;
  minZ: string;
  name: string;
  owner: string;
  projectId: string;
  query: string;
  timeWindow: string;
  treatment: string;
  workflowIds: string[];
}

type FieldName = keyof FlagGuardrailFormData;

export const FLAG_GUARDRAIL_FORM_FIELDS = {
  cohorts: 'cohorts',
  control: 'control',
  description: 'description',
  environment: 'environment',
  flag: 'flag',
  highThreshold: 'highThreshold',
  lowThreshold: 'lowThreshold',
  markerId: 'markerId',
  metric: 'metric',
  minSessions: 'minSessions',
  minZ: 'minZ',
  name: 'name',
  owner: 'owner',
  projectId: 'projectId',
  query: 'query',
  timeWindow: 'timeWindow',
  treatment: 'treatment',
  workflowIds: 'workflowIds',
} satisfies Record<FieldName, FieldName>;

/**
 * The backend's defaults (`src/sentry/sessions_v2/flag_guardrail.py`).
 */
export const FLAG_GUARDRAIL_DEFAULT_FORM_DATA: Partial<FlagGuardrailFormData> = {
  flag: '',
  treatment: 'true',
  control: 'false',
  metric: 'healthy_rate',
  markerId: '',
  cohorts: ['browser.name'],
  query: '',
  timeWindow: '21600',
  minSessions: '20',
  minZ: '3',
  highThreshold: '10',
  lowThreshold: '5',
};

export function useFlagGuardrailFormField<T extends FieldName>(
  name: T
): FlagGuardrailFormData[T] | undefined {
  return useFormField(name);
}

function toNumber(value: string | undefined): number | null {
  if (value === undefined || value.trim() === '') {
    return null;
  }
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function toShare(points: number) {
  return points / 100;
}

function toPoints(share: number) {
  return Number((share * 100).toPrecision(10));
}

/**
 * The conditions compare the excess bad share of flag-on sessions over flag-off
 * ones, 0 while it is not significant: a threshold per priority, resolving once
 * the excess is back under the lowest one.
 */
export function flagGuardrailFormDataToEndpointPayload(
  data: FlagGuardrailFormData
): FlagGuardrailDetectorUpdatePayload {
  const high = toNumber(data.highThreshold);
  const low = toNumber(data.lowThreshold);
  const conditions: FlagGuardrailDetectorUpdatePayload['conditionGroup']['conditions'] =
    [];
  if (high !== null) {
    conditions.push({
      type: DataConditionType.GREATER,
      comparison: toShare(high),
      conditionResult: DetectorPriorityLevel.HIGH,
    });
  }
  if (low !== null) {
    conditions.push({
      type: DataConditionType.GREATER,
      comparison: toShare(low),
      conditionResult: DetectorPriorityLevel.MEDIUM,
    });
  }
  const resolveAt = low ?? high;
  if (resolveAt !== null) {
    conditions.push({
      type: DataConditionType.LESS_OR_EQUAL,
      comparison: toShare(resolveAt),
      conditionResult: DetectorPriorityLevel.OK,
    });
  }

  const config: FlagGuardrailDetectorConfig = {
    flag: data.flag.trim(),
    treatment: data.treatment.trim() || 'true',
    control: data.control.trim() || 'false',
    metric: data.metric,
    cohorts: data.cohorts ?? [],
    query: data.query || undefined,
    environment: data.environment || null,
    timeWindow: toNumber(data.timeWindow) ?? 21600,
    minSessions: toNumber(data.minSessions) ?? 20,
    minZ: toNumber(data.minZ) ?? 3,
  };
  if (data.metric === 'marker_rate') {
    config.markerId = data.markerId;
  }

  return {
    name: data.name || t('%s rollout guardrail', config.flag || t('Flag')),
    type: 'flag_rollout_guardrail',
    projectId: data.projectId,
    owner: data.owner || null,
    description: data.description || null,
    workflowIds: data.workflowIds || [],
    conditionGroup: {logicType: DataConditionGroupLogicType.ANY, conditions},
    config,
  };
}

export function flagGuardrailSavedDetectorToFormData(
  detector: FlagGuardrailDetector
): FlagGuardrailFormData {
  const {config} = detector;
  const conditions = detector.conditionGroup?.conditions ?? [];
  const threshold = (priority: DetectorPriorityLevel) => {
    const comparison = conditions.find(c => c.conditionResult === priority)?.comparison;
    return typeof comparison === 'number' ? String(toPoints(comparison)) : '';
  };
  return {
    name: detector.name,
    projectId: detector.projectId,
    owner: detector.owner ? `${detector.owner.type}:${detector.owner.id}` : '',
    description: detector.description || null,
    workflowIds: detector.workflowIds,
    environment: config.environment ?? '',
    flag: config.flag,
    treatment: config.treatment ?? 'true',
    control: config.control ?? 'false',
    metric: config.metric,
    markerId: config.markerId ?? '',
    // The backend compares browser.name when a guardrail names no cohorts.
    cohorts: config.cohorts ?? ['browser.name'],
    query: config.query ?? '',
    timeWindow: String(config.timeWindow ?? 21600),
    minSessions: String(config.minSessions ?? 20),
    minZ: String(config.minZ ?? 3),
    highThreshold: threshold(DetectorPriorityLevel.HIGH),
    lowThreshold: threshold(DetectorPriorityLevel.MEDIUM),
  };
}

/**
 * One line for lists and embeds, e.g. "fast_checkout: unhealthy sessions +10 pts
 * with the flag on, by browser.name".
 */
export function describeFlagGuardrailDetector(detector: FlagGuardrailDetector) {
  const {config} = detector;
  const conditions = detector.conditionGroup?.conditions ?? [];
  const high = conditions.find(c => c.conditionResult === DetectorPriorityLevel.HIGH);
  const points =
    typeof high?.comparison === 'number' ? String(toPoints(high.comparison)) : '?';
  const rate =
    config.metric === 'healthy_rate'
      ? t('unhealthy sessions')
      : config.metric === 'crash_free_rate'
        ? t('crashed sessions')
        : t('marker rate');
  const cohorts = config.cohorts ?? ['browser.name'];
  const by = cohorts.length ? t(', by %s', cohorts.join(', ')) : '';
  return t('%s: %s +%s pts with the flag on%s', config.flag, rate, points, by);
}
