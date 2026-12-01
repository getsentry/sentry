import {withFieldGroup} from '@sentry/scraps/form';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';

import {ProjectField} from './projectField';

export const ProjectSection = withFieldGroup({
  defaultValues: {projectId: ''},
  props: {} as {step?: number},
  render: ({group, step}) => (
    <Container>
      <FormSection
        step={step}
        title={t('Choose a Project')}
        description={t('This is where issues will be created.')}
      >
        <ProjectField form={group} fields={{projectId: 'projectId'}} />
      </FormSection>
    </Container>
  ),
});
