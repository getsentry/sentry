import {useTheme} from '@emotion/react';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {CronDetector} from 'sentry/types/workflowEngine/detectors';
import {isRecord} from 'sentry/utils/object/isRecord';
import {AutomateSection} from 'sentry/views/detectors/components/forms/automateSection';
import {useInitialDetectorDraft} from 'sentry/views/detectors/components/forms/common/detectorDraft';
import {
  useEditDetectorForm,
  useNewDetectorForm,
} from 'sentry/views/detectors/components/forms/detectorForm';
import {DetectorFormBreadcrumbs} from 'sentry/views/detectors/components/forms/scraps/common/breadcrumbs';
import {IssueOwnershipSection} from 'sentry/views/detectors/components/forms/scraps/common/issueOwnershipSection';
import {ProjectSection} from 'sentry/views/detectors/components/forms/scraps/common/projectSection';
import {useDetectorFormProject} from 'sentry/views/detectors/components/forms/scraps/common/useDetectorFormProject';
import {EditDetectorLayout} from 'sentry/views/detectors/components/forms/scraps/editDetectorLayout';
import {NewDetectorLayout} from 'sentry/views/detectors/components/forms/scraps/newDetectorLayout';
import {useCronsUpsertGuideState} from 'sentry/views/insights/crons/components/useCronsUpsertGuideState';
import {ScheduleType} from 'sentry/views/insights/crons/types';

import {CRON_DETECTOR_DRAFT_SCHEMA} from './cronDraftConfig';
import {CronIssuePreview} from './cronIssuePreview';
import {CronDetectorFormDetectSection} from './detect';
import {
  CronDetectorFormContext,
  cronFormDataToEndpointPayload,
  cronSavedDetectorToFormData,
  DEFAULT_CRON_DETECTOR_FORM_DATA,
  useCronDetectorForm,
  type CronDetectorFormData,
} from './fields';
import {InstrumentationGuide} from './instrumentationGuide';
import {PreviewSection} from './previewSection';
import {CronDetectorFormResolveSection} from './resolve';

function useIsShowingPlatformGuide() {
  const {platformKey, guideKey} = useCronsUpsertGuideState();
  return Boolean(platformKey && guideKey !== 'manual');
}

function mapCronDetectorFormErrors(
  error: Record<string, unknown> | undefined,
  values: CronDetectorFormData
) {
  const dataSources = error?.dataSources;
  if (!isRecord(dataSources)) {
    return error;
  }

  if ('slug' in dataSources) {
    return {...error, name: dataSources.slug};
  }

  if (isRecord(dataSources.config)) {
    const {config} = dataSources;
    const {
      schedule,
      checkin_margin,
      max_runtime,
      failure_issue_threshold,
      recovery_threshold,
      schedule_type,
      ...rest
    } = config;
    const scheduleField =
      values.scheduleType === ScheduleType.INTERVAL
        ? 'scheduleIntervalValue'
        : 'scheduleCrontab';

    return {
      ...error,
      ...rest,
      [scheduleField]: schedule,
      checkinMargin: checkin_margin ?? rest.checkinMargin,
      maxRuntime: max_runtime ?? rest.maxRuntime,
      failureIssueThreshold: failure_issue_threshold ?? rest.failureIssueThreshold,
      recoveryThreshold: recovery_threshold ?? rest.recoveryThreshold,
      scheduleType: schedule_type ?? rest.scheduleType,
    };
  }

  return {...error, ...dataSources};
}

function CronDetectorForm({
  detector,
  hideInstrumentationGuide = false,
  isDraft = false,
}: {
  detector?: CronDetector;
  hideInstrumentationGuide?: boolean;
  isDraft?: boolean;
}) {
  const form = useCronDetectorForm();
  const project = useDetectorFormProject();
  const dataSource = detector?.dataSources[0];
  const theme = useTheme();
  const showingPlatformGuide = useIsShowingPlatformGuide() && !hideInstrumentationGuide;

  return (
    <Stack gap="2xl" maxWidth={theme.breakpoints.xl}>
      {!detector && !hideInstrumentationGuide && (
        <InstrumentationGuide
          projectId={project.id}
          skipDetectionForInitialProject={isDraft}
        />
      )}
      <Stack
        data-test-id="form-sections"
        style={showingPlatformGuide ? {display: 'none'} : undefined}
        gap="2xl"
      >
        {dataSource?.queryObj.isUpserting && (
          <Alert variant="warning">
            {t(
              'This monitor is managed in code and updates automatically with each check-in. Changes made here may be overwritten!'
            )}
          </Alert>
        )}
        <PreviewSection />
        <ProjectSection form={form} fields={{projectId: 'projectId'}} step={1} />
        <CronDetectorFormDetectSection step={2} />
        <CronDetectorFormResolveSection step={3} />
        <IssueOwnershipSection
          form={form}
          fields={{projectId: 'projectId', description: 'description', owner: 'owner'}}
          step={4}
        />
        <CronIssuePreview step={5} />
        <AutomateSection
          form={form}
          fields={{workflowIds: 'workflowIds'}}
          project={project}
          step={6}
        />
      </Stack>
    </Stack>
  );
}

export function NewCronDetectorForm({
  duplicateDetector,
}: {
  duplicateDetector?: CronDetector;
}) {
  const hasDraft = Boolean(useInitialDetectorDraft());
  const hideInstrumentationGuide = Boolean(duplicateDetector);
  const showingPlatformGuide = useIsShowingPlatformGuide() && !hideInstrumentationGuide;
  const form = useNewDetectorForm({
    detectorType: 'monitor_check_in_failure',
    draftSchema: CRON_DETECTOR_DRAFT_SCHEMA,
    formDataToEndpointPayload: cronFormDataToEndpointPayload,
    defaultValues: duplicateDetector
      ? cronSavedDetectorToFormData(duplicateDetector)
      : DEFAULT_CRON_DETECTOR_FORM_DATA,
    mapFormErrors: mapCronDetectorFormErrors,
  });

  return (
    <CronDetectorFormContext.Provider value={form}>
      <NewDetectorLayout
        form={form}
        breadcrumbs={<DetectorFormBreadcrumbs form={form} fields={{name: 'name'}} />}
        disabledCreate={
          showingPlatformGuide
            ? t(
                'Using Auto-Instrumentation does not require you to create a monitor via the Sentry UI'
              )
            : undefined
        }
      >
        <CronDetectorForm
          hideInstrumentationGuide={hideInstrumentationGuide}
          isDraft={hasDraft}
        />
      </NewDetectorLayout>
    </CronDetectorFormContext.Provider>
  );
}

export function EditExistingCronDetectorForm({detector}: {detector: CronDetector}) {
  const form = useEditDetectorForm({
    detector,
    formDataToEndpointPayload: cronFormDataToEndpointPayload,
    defaultValues: cronSavedDetectorToFormData(detector),
    mapFormErrors: mapCronDetectorFormErrors,
  });

  return (
    <CronDetectorFormContext.Provider value={form}>
      <EditDetectorLayout
        detector={detector}
        form={form}
        breadcrumbs={<DetectorFormBreadcrumbs form={form} fields={{name: 'name'}} />}
      >
        <CronDetectorForm detector={detector} />
      </EditDetectorLayout>
    </CronDetectorFormContext.Provider>
  );
}
