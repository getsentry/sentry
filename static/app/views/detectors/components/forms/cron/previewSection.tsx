import {useDebouncedValue} from '@tanstack/react-pacer';

import {t} from 'sentry/locale';
import {SchedulePreview} from 'sentry/views/detectors/components/forms/common/schedulePreview';
import {SchedulePreviewStatus} from 'sentry/views/detectors/hooks/useMonitorsScheduleSampleBuckets';
import {ScheduleType} from 'sentry/views/insights/crons/types';

import {DEFAULT_CRON_DETECTOR_FORM_DATA, useCronDetectorFormField} from './fields';

const statusToText: Record<SchedulePreviewStatus, string> = {
  [SchedulePreviewStatus.OK]: t('Okay'),
  [SchedulePreviewStatus.ERROR]: t('Failed'),
  [SchedulePreviewStatus.SUB_FAILURE_ERROR]: t('Failed (Sub-Threshold)'),
  [SchedulePreviewStatus.SUB_RECOVERY_OK]: t('Okay (Sub-Threshold)'),
};

const DEBOUNCE_DELAY = 300;

export function PreviewSection() {
  const scheduleType = useCronDetectorFormField('scheduleType');
  const scheduleCrontab =
    useCronDetectorFormField('scheduleCrontab') ||
    DEFAULT_CRON_DETECTOR_FORM_DATA.scheduleCrontab;
  const scheduleIntervalValue =
    useCronDetectorFormField('scheduleIntervalValue') ??
    DEFAULT_CRON_DETECTOR_FORM_DATA.scheduleIntervalValue;
  const scheduleIntervalUnit = useCronDetectorFormField('scheduleIntervalUnit');
  const timezone =
    useCronDetectorFormField('timezone') || DEFAULT_CRON_DETECTOR_FORM_DATA.timezone;
  const failureIssueThreshold =
    useCronDetectorFormField('failureIssueThreshold') ??
    DEFAULT_CRON_DETECTOR_FORM_DATA.failureIssueThreshold;
  const recoveryThreshold =
    useCronDetectorFormField('recoveryThreshold') ??
    DEFAULT_CRON_DETECTOR_FORM_DATA.recoveryThreshold;

  // Debouncing typed fields
  const [debouncedScheduleCrontab] = useDebouncedValue(scheduleCrontab, {
    wait: DEBOUNCE_DELAY,
  });
  const [debouncedFailureIssueThreshold] = useDebouncedValue(failureIssueThreshold, {
    wait: DEBOUNCE_DELAY,
  });
  const [debouncedRecoveryThreshold] = useDebouncedValue(recoveryThreshold, {
    wait: DEBOUNCE_DELAY,
  });

  const schedule =
    scheduleType === ScheduleType.CRONTAB
      ? {type: ScheduleType.CRONTAB as const, value: debouncedScheduleCrontab}
      : {
          type: ScheduleType.INTERVAL as const,
          value: scheduleIntervalValue,
          unit: scheduleIntervalUnit,
        };

  return (
    <SchedulePreview
      statusToText={statusToText}
      schedule={schedule}
      timezone={timezone}
      failureIssueThreshold={debouncedFailureIssueThreshold}
      recoveryThreshold={debouncedRecoveryThreshold}
    />
  );
}
