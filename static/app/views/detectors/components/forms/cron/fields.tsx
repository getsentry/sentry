import {useStore} from '@sentry/scraps/form';

import type {
  CronDetector,
  CronDetectorUpdatePayload,
} from 'sentry/types/workflowEngine/detectors';
import {DEFAULT_CHECKIN_MARGIN, DEFAULT_MAX_RUNTIME} from 'sentry/utils/monitor/cron';
import {createDetectorFormContext} from 'sentry/views/detectors/components/forms/detectorForm';
import {
  ScheduleType,
  type MonitorConfig,
  type MonitorIntervalUnit,
} from 'sentry/views/insights/crons/types';

const CRON_DEFAULT_TIMEZONE = 'UTC';
const DEFAULT_CRONTAB = '0 0 * * *';
const CRON_DEFAULT_SCHEDULE_INTERVAL_VALUE = 1;
const CRON_DEFAULT_SCHEDULE_INTERVAL_UNIT = 'day';

export interface CronDetectorFormData {
  checkinMargin: number | null;
  description: string | null;
  failureIssueThreshold: number | null;
  maxRuntime: number | null;
  name: string;
  owner: string;
  projectId: string;
  recoveryThreshold: number | null;
  scheduleCrontab: string;
  scheduleIntervalUnit: MonitorIntervalUnit;
  scheduleIntervalValue: number | null;
  scheduleType: ScheduleType;
  timezone: string;
  workflowIds: string[];
}

export const DEFAULT_CRON_DETECTOR_FORM_DATA = {
  checkinMargin: DEFAULT_CHECKIN_MARGIN,
  description: null,
  failureIssueThreshold: 1,
  maxRuntime: DEFAULT_MAX_RUNTIME,
  name: '',
  owner: '',
  projectId: '',
  recoveryThreshold: 1,
  scheduleCrontab: DEFAULT_CRONTAB,
  scheduleIntervalUnit: CRON_DEFAULT_SCHEDULE_INTERVAL_UNIT,
  scheduleIntervalValue: CRON_DEFAULT_SCHEDULE_INTERVAL_VALUE,
  scheduleType: ScheduleType.CRONTAB,
  timezone: CRON_DEFAULT_TIMEZONE,
  workflowIds: [],
} satisfies CronDetectorFormData;
export const {FormContext: CronDetectorFormContext, useForm: useCronDetectorForm} =
  createDetectorFormContext<CronDetectorFormData>();

export function useCronDetectorFormField<T extends keyof CronDetectorFormData>(
  name: T
): CronDetectorFormData[T] {
  const form = useCronDetectorForm();
  return useStore(form.store, state => state.values[name]);
}

export function cronFormDataToEndpointPayload(
  data: CronDetectorFormData
): CronDetectorUpdatePayload {
  const commonConfig = {
    checkin_margin: data.checkinMargin,
    failure_issue_threshold: data.failureIssueThreshold,
    max_runtime: data.maxRuntime,
    recovery_threshold: data.recoveryThreshold,
    timezone: data.timezone,
  };

  const config: MonitorConfig =
    data.scheduleType === ScheduleType.CRONTAB
      ? {
          ...commonConfig,
          schedule: data.scheduleCrontab,
          schedule_type: ScheduleType.CRONTAB,
        }
      : {
          ...commonConfig,
          schedule: [
            data.scheduleIntervalValue ?? CRON_DEFAULT_SCHEDULE_INTERVAL_VALUE,
            data.scheduleIntervalUnit,
          ] as const,
          schedule_type: ScheduleType.INTERVAL,
        };

  const name = data.name || 'New Monitor';
  return {
    type: 'monitor_check_in_failure',
    name,
    description: data.description || null,
    owner: data.owner,
    projectId: data.projectId,
    workflowIds: data.workflowIds,
    dataSources: [{name, config}],
  };
}

export function cronSavedDetectorToFormData(
  detector: CronDetector
): CronDetectorFormData {
  const dataSource = detector.dataSources?.[0];

  const common = {
    name: detector.name,
    owner: detector.owner ? `${detector.owner?.type}:${detector.owner?.id}` : '',
    projectId: detector.projectId,
  };

  const config = dataSource.queryObj.config;

  return {
    ...common,
    checkinMargin: config.checkin_margin,
    failureIssueThreshold:
      config.failure_issue_threshold ??
      DEFAULT_CRON_DETECTOR_FORM_DATA.failureIssueThreshold,
    recoveryThreshold:
      config.recovery_threshold ?? DEFAULT_CRON_DETECTOR_FORM_DATA.recoveryThreshold,
    maxRuntime: config.max_runtime,
    scheduleCrontab: Array.isArray(config.schedule) ? DEFAULT_CRONTAB : config.schedule,
    scheduleIntervalValue: Array.isArray(config.schedule)
      ? config.schedule[0]
      : CRON_DEFAULT_SCHEDULE_INTERVAL_VALUE,
    scheduleIntervalUnit: Array.isArray(config.schedule)
      ? config.schedule[1]
      : CRON_DEFAULT_SCHEDULE_INTERVAL_UNIT,
    scheduleType: config.schedule_type ?? ScheduleType.CRONTAB,
    timezone: config.timezone ?? CRON_DEFAULT_TIMEZONE,
    workflowIds: detector.workflowIds,
    description: detector.description || null,
  };
}
