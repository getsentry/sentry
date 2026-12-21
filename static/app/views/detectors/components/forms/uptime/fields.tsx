import {z} from 'zod';

import {useStore} from '@sentry/scraps/form';

import {t} from 'sentry/locale';
import type {
  UptimeDetector,
  UptimeDetectorUpdatePayload,
} from 'sentry/types/workflowEngine/detectors';
import {createDetectorFormContext} from 'sentry/views/detectors/components/forms/detectorForm';
import {
  createEmptyAssertionRoot,
  getNormalizedUptimeAssertion,
} from 'sentry/views/detectors/components/uptime/assertions/field';
import type {
  UptimeAndOp,
  UptimeAssertion,
} from 'sentry/views/detectors/components/uptime/types';
import {UptimeMonitorMode} from 'sentry/views/detectors/components/uptime/types';
import {getDetectorEnvironment} from 'sentry/views/detectors/utils/getDetectorEnvironment';

export const UPTIME_DEFAULT_RECOVERY_THRESHOLD = 1;
export const UPTIME_DEFAULT_DOWNTIME_THRESHOLD = 3;
export const uptimeThresholdSchema = z
  .int()
  .min(1, t('Enter a threshold of at least 1'))
  .nullable();

export const UPTIME_HTTP_METHOD_OPTIONS = [
  'GET',
  'POST',
  'HEAD',
  'PUT',
  'DELETE',
  'PATCH',
  'OPTIONS',
] as const;

const MINUTE = 60;
export const UPTIME_VALID_INTERVALS_SEC = [
  MINUTE * 1,
  MINUTE * 5,
  MINUTE * 10,
  MINUTE * 20,
  MINUTE * 30,
  MINUTE * 60,
];

// TanStack Form cannot infer field paths through the recursive assertion tree.
type UptimeAssertionFieldValue = {
  root: Omit<UptimeAndOp, 'children'> & {children: unknown[]};
};

export interface UptimeDetectorFormData {
  assertion: UptimeAssertionFieldValue | null;
  body: string;
  description: string | null;
  downtimeThreshold: number | null;
  environment: string;
  headers: Array<[string, string]>;
  intervalSeconds: number;
  method: string;
  name: string;
  owner: string;
  projectId: string;
  recoveryThreshold: number | null;
  timeoutMs: number;
  traceSampling: boolean;
  url: string;
  workflowIds: string[];
}

export const DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP: UptimeDetectorFormData = {
  assertion: null,
  body: '',
  description: null,
  downtimeThreshold: UPTIME_DEFAULT_DOWNTIME_THRESHOLD,
  environment: '',
  headers: [],
  intervalSeconds: 60,
  method: 'GET',
  name: '',
  owner: '',
  projectId: '',
  recoveryThreshold: UPTIME_DEFAULT_RECOVERY_THRESHOLD,
  timeoutMs: 5000,
  traceSampling: false,
  url: '',
  workflowIds: [],
};

export const {FormContext: UptimeDetectorFormContext, useForm: useUptimeDetectorForm} =
  createDetectorFormContext<UptimeDetectorFormData>();

export function useUptimeDetectorFormField<T extends keyof UptimeDetectorFormData>(
  name: T
) {
  const form = useUptimeDetectorForm();
  return useStore(form.store, state => state.values[name]);
}

export function uptimeMethodHasBody(method: string) {
  return !['GET', 'HEAD', 'OPTIONS'].includes(method);
}

export function readUptimeAssertion(value: UptimeDetectorFormData['assertion']) {
  return value as UptimeAssertion | null;
}

export function getUptimeRequestData(data: UptimeDetectorFormData) {
  return {
    intervalSeconds: data.intervalSeconds,
    method: data.method,
    timeoutMs: data.timeoutMs,
    traceSampling: data.traceSampling,
    url: data.url,
    headers: data.headers,
    body: data.body || null,
    assertion: getNormalizedUptimeAssertion(readUptimeAssertion(data.assertion)),
  };
}

export function uptimeFormDataToEndpointPayload(
  data: UptimeDetectorFormData
): UptimeDetectorUpdatePayload {
  return {
    type: 'uptime_domain_failure',
    name: data.name || 'New Monitor',
    owner: data.owner,
    projectId: data.projectId,
    workflowIds: data.workflowIds,
    description: data.description || null,
    dataSources: [getUptimeRequestData(data)],
    config: {
      mode: UptimeMonitorMode.MANUAL,
      recoveryThreshold: data.recoveryThreshold ?? UPTIME_DEFAULT_RECOVERY_THRESHOLD,
      downtimeThreshold: data.downtimeThreshold ?? UPTIME_DEFAULT_DOWNTIME_THRESHOLD,
      environment: data.environment ? data.environment : null,
    },
  };
}

export function uptimeSavedDetectorToFormData(
  detector: UptimeDetector
): UptimeDetectorFormData {
  const dataSource = detector.dataSources?.[0];
  const environment = getDetectorEnvironment(detector) ?? '';
  const recoveryThreshold =
    detector.config?.recoveryThreshold ?? UPTIME_DEFAULT_RECOVERY_THRESHOLD;
  const downtimeThreshold =
    detector.config?.downtimeThreshold ?? UPTIME_DEFAULT_DOWNTIME_THRESHOLD;

  const common = {
    name: detector.name,
    environment,
    owner: detector.owner ? `${detector.owner?.type}:${detector.owner?.id}` : '',
    projectId: detector.projectId,
    recoveryThreshold,
    downtimeThreshold,
    description: detector.description || null,
  };

  if (dataSource?.type === 'uptime_subscription') {
    return {
      ...common,
      intervalSeconds: dataSource.queryObj.intervalSeconds,
      method: dataSource.queryObj.method,
      timeoutMs: dataSource.queryObj.timeoutMs,
      traceSampling: dataSource.queryObj.traceSampling,
      url: dataSource.queryObj.url,
      headers: dataSource.queryObj.headers,
      body: dataSource.queryObj.body ?? '',
      assertion: dataSource.queryObj.assertion ?? {root: createEmptyAssertionRoot()},
      workflowIds: detector.workflowIds,
    };
  }

  return {
    ...common,
    intervalSeconds: DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP.intervalSeconds,
    method: DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP.method,
    timeoutMs: DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP.timeoutMs,
    traceSampling: DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP.traceSampling,
    url: 'https://example.com',
    headers: DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP.headers,
    body: DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP.body,
    assertion: {root: createEmptyAssertionRoot()},
    workflowIds: detector.workflowIds,
  };
}
