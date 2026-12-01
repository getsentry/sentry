import {useMemo, useState} from 'react';
import {useTheme} from '@emotion/react';

import {Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import type {UptimeDetector} from 'sentry/types/workflowEngine/detectors';
import {AutomateSection} from 'sentry/views/detectors/components/forms/automateSection';
import {useInitialDetectorDraft} from 'sentry/views/detectors/components/forms/common/detectorDraft';
import {useStepCounter} from 'sentry/views/detectors/components/forms/common/useStepCounter';
import {
  useEditDetectorForm,
  useNewDetectorForm,
} from 'sentry/views/detectors/components/forms/detectorForm';
import {DetectorFormBreadcrumbs} from 'sentry/views/detectors/components/forms/scraps/common/breadcrumbs';
import {IssueOwnershipSection} from 'sentry/views/detectors/components/forms/scraps/common/issueOwnershipSection';
import {ProjectEnvironmentSection} from 'sentry/views/detectors/components/forms/scraps/common/projectEnvironmentSection';
import {useDetectorFormProject} from 'sentry/views/detectors/components/forms/scraps/common/useDetectorFormProject';
import {useSetAutomaticName} from 'sentry/views/detectors/components/forms/scraps/common/useSetAutomaticName';
import {EditDetectorLayout} from 'sentry/views/detectors/components/forms/scraps/editDetectorLayout';
import {NewDetectorLayout} from 'sentry/views/detectors/components/forms/scraps/newDetectorLayout';
import {createDefaultAssertionRoot} from 'sentry/views/detectors/components/uptime/assertions/field';
import {createMapFormErrors} from 'sentry/views/detectors/components/uptime/formErrors';
import {
  PreviewCheckResultProvider,
  usePreviewCheckResult,
} from 'sentry/views/detectors/components/uptime/previewCheckContext';
import {useUptimeAssertionFeatures} from 'sentry/views/detectors/components/uptime/useUptimeAssertionFeatures';

import {ConnectedTestUptimeMonitorButton} from './connectedTestUptimeMonitorButton';
import {UptimeDetectorFormDetectSection} from './detect';
import {
  DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP,
  useUptimeDetectorForm,
  useUptimeDetectorFormField,
  UptimeDetectorFormContext,
  uptimeFormDataToEndpointPayload,
  uptimeSavedDetectorToFormData,
} from './fields';
import {formatUptimeUrl} from './formatUptimeUrl';
import {PreviewSection} from './previewSection';
import {UptimeRegionWarning} from './regionWarning';
import {UptimeDetectorResolveSection} from './resolve';
import {
  getUptimeDuplicateFormData,
  UPTIME_DETECTOR_DRAFT_SCHEMA,
} from './uptimeDraftConfig';
import {UptimeIssuePreview} from './uptimeIssuePreview';
import {UptimeDetectorVerificationSection} from './verification';

function UptimeDetectorForm() {
  const theme = useTheme();
  const {hasRuntimeAssertions} = useUptimeAssertionFeatures();
  const nextStep = useStepCounter();
  const form = useUptimeDetectorForm();
  const project = useDetectorFormProject();
  const url = useUptimeDetectorFormField('url');
  const urlName = formatUptimeUrl(url);
  useSetAutomaticName(urlName ? t('Uptime check for %s', urlName) : null, name => {
    if (form.getFieldValue('name') !== name) {
      form.setFieldValue('name', name, {dontRunListeners: true});
    }
  });

  return (
    <Stack gap="2xl" maxWidth={theme.breakpoints.lg}>
      <UptimeRegionWarning />
      <PreviewSection />
      <ProjectEnvironmentSection
        form={form}
        fields={{projectId: 'projectId', environment: 'environment'}}
        step={nextStep()}
        environment={{includeAllEnvironments: false, required: true}}
      />
      <UptimeDetectorFormDetectSection step={nextStep()} />
      {hasRuntimeAssertions && <UptimeDetectorVerificationSection step={nextStep()} />}
      <UptimeDetectorResolveSection step={nextStep()} />
      <IssueOwnershipSection
        form={form}
        fields={{projectId: 'projectId', description: 'description', owner: 'owner'}}
        step={nextStep()}
      />
      <UptimeIssuePreview step={nextStep()} />
      <AutomateSection
        form={form}
        fields={{workflowIds: 'workflowIds'}}
        project={project}
        step={nextStep()}
      />
    </Stack>
  );
}

export function NewUptimeDetectorForm({
  duplicateDetector,
}: {
  duplicateDetector?: UptimeDetector;
}) {
  return (
    <PreviewCheckResultProvider>
      <NewUptimeDetectorFormContent duplicateDetector={duplicateDetector} />
    </PreviewCheckResultProvider>
  );
}

function NewUptimeDetectorFormContent({
  duplicateDetector,
}: {
  duplicateDetector?: UptimeDetector;
}) {
  const {hasRuntimeAssertions} = useUptimeAssertionFeatures();
  const previewCheckResult = usePreviewCheckResult();
  const draft = useInitialDetectorDraft();
  const [defaultValues] = useState(() =>
    duplicateDetector
      ? getUptimeDuplicateFormData(duplicateDetector, draft ?? undefined)
      : {
          ...DEFAULT_UPTIME_DETECTOR_FORM_DATA_MAP,
          assertion: hasRuntimeAssertions ? {root: createDefaultAssertionRoot()} : null,
        }
  );
  const form = useNewDetectorForm({
    detectorType: 'uptime_domain_failure',
    draftSchema: UPTIME_DETECTOR_DRAFT_SCHEMA,
    defaultValues,
    formDataToEndpointPayload: uptimeFormDataToEndpointPayload,
    mapFormErrors: createMapFormErrors(previewCheckResult),
  });

  return (
    <UptimeDetectorFormContext.Provider value={form}>
      <NewDetectorLayout
        form={form}
        breadcrumbs={<DetectorFormBreadcrumbs form={form} fields={{name: 'name'}} />}
        extraFooterButton={
          hasRuntimeAssertions ? <ConnectedTestUptimeMonitorButton /> : undefined
        }
      >
        <UptimeDetectorForm />
      </NewDetectorLayout>
    </UptimeDetectorFormContext.Provider>
  );
}

export function EditExistingUptimeDetectorForm({detector}: {detector: UptimeDetector}) {
  return (
    <PreviewCheckResultProvider key={detector.id}>
      <EditExistingUptimeDetectorFormContent detector={detector} />
    </PreviewCheckResultProvider>
  );
}

function EditExistingUptimeDetectorFormContent({detector}: {detector: UptimeDetector}) {
  const {hasRuntimeAssertions} = useUptimeAssertionFeatures();
  const previewCheckResult = usePreviewCheckResult();
  const defaultValues = useMemo(
    () => uptimeSavedDetectorToFormData(detector),
    [detector]
  );
  const form = useEditDetectorForm({
    detector,
    defaultValues,
    formDataToEndpointPayload: uptimeFormDataToEndpointPayload,
    mapFormErrors: createMapFormErrors(previewCheckResult),
  });

  return (
    <UptimeDetectorFormContext.Provider value={form}>
      <EditDetectorLayout
        form={form}
        detector={detector}
        breadcrumbs={<DetectorFormBreadcrumbs form={form} fields={{name: 'name'}} />}
        extraFooterButton={
          hasRuntimeAssertions ? (
            <ConnectedTestUptimeMonitorButton size="sm" />
          ) : undefined
        }
      >
        <UptimeDetectorForm />
      </EditDetectorLayout>
    </UptimeDetectorFormContext.Provider>
  );
}
