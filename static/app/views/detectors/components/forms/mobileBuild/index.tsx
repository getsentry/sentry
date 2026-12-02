import {useTheme} from '@emotion/react';

import {useStore} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';

import {PreprodSearchBar} from 'sentry/components/preprod/preprodSearchBar';
import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import type {PreprodDetector} from 'sentry/types/workflowEngine/detectors';
import {AutomateSection} from 'sentry/views/detectors/components/forms/automateSection';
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
import {STATUS_CHECK_ALLOWED_FILTER_KEYS} from 'sentry/views/settings/project/preprod/types';

import {MobileBuildDetectSection} from './detectSection';
import {PREPROD_DETECTOR_DRAFT_SCHEMA} from './mobileBuildDraftConfig';
import {
  getRequiredThresholdError,
  PREPROD_DEFAULT_FORM_DATA,
  PreprodDetectorFormContext,
  preprodFormDataToEndpointPayload,
  preprodSavedDetectorToFormData,
  usePreprodDetectorForm,
  usePreprodDetectorFormField,
} from './mobileBuildFormData';
import {MobileBuildPreviewSection} from './previewSection';

function MobileBuildDetectorForm() {
  const theme = useTheme();
  const form = usePreprodDetectorForm();
  const project = useDetectorFormProject();
  const query = usePreprodDetectorFormField('query');

  return (
    <Stack gap="2xl" maxWidth={theme.breakpoints.lg}>
      <ProjectSection form={form} fields={{projectId: 'projectId'}} step={1} />
      <MobileBuildDetectSection />
      <Container>
        <FormSection
          step={4}
          title={t('Filters')}
          description={t(
            'Narrow down which builds are monitored by filtering on build attributes.'
          )}
        >
          <PreprodSearchBar
            initialQuery={query}
            projects={[Number(project.id)]}
            onSearch={value => form.setFieldValue('query', value)}
            searchSource="mobile_build_detector_form"
            disallowFreeText
            disallowHas
            disallowLogicalOperators
            allowedKeys={STATUS_CHECK_ALLOWED_FILTER_KEYS}
          />
        </FormSection>
      </Container>
      <IssueOwnershipSection
        form={form}
        fields={{projectId: 'projectId', description: 'description', owner: 'owner'}}
        step={5}
      />
      <MobileBuildPreviewSection step={6} />
      <AutomateSection
        form={form}
        fields={{workflowIds: 'workflowIds'}}
        project={project}
        step={7}
      />
    </Stack>
  );
}

export function NewPreprodDetectorForm({
  duplicateDetector,
}: {
  duplicateDetector?: PreprodDetector;
}) {
  const form = useNewDetectorForm({
    detectorType: 'preprod_size_analysis',
    draftSchema: PREPROD_DETECTOR_DRAFT_SCHEMA,
    formDataToEndpointPayload: preprodFormDataToEndpointPayload,
    defaultValues: duplicateDetector
      ? preprodSavedDetectorToFormData(duplicateDetector)
      : PREPROD_DEFAULT_FORM_DATA,
  });
  const disabledCreate = useStore(
    form.store,
    state => getRequiredThresholdError(state.values)?.message
  );

  return (
    <PreprodDetectorFormContext.Provider value={form}>
      <NewDetectorLayout
        form={form}
        disabledCreate={disabledCreate}
        breadcrumbs={<DetectorFormBreadcrumbs form={form} fields={{name: 'name'}} />}
      >
        <MobileBuildDetectorForm />
      </NewDetectorLayout>
    </PreprodDetectorFormContext.Provider>
  );
}

export function EditExistingPreprodDetectorForm({detector}: {detector: PreprodDetector}) {
  const form = useEditDetectorForm({
    detector,
    formDataToEndpointPayload: preprodFormDataToEndpointPayload,
    defaultValues: preprodSavedDetectorToFormData(detector),
  });

  return (
    <PreprodDetectorFormContext.Provider value={form}>
      <EditDetectorLayout
        detector={detector}
        form={form}
        breadcrumbs={<DetectorFormBreadcrumbs form={form} fields={{name: 'name'}} />}
      >
        <MobileBuildDetectorForm />
      </EditDetectorLayout>
    </PreprodDetectorFormContext.Provider>
  );
}
