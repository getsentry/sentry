import {withFieldGroup} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';

import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';

import {EnvironmentField, type EnvironmentConfig} from './environmentField';
import {ProjectField} from './projectField';

export type {EnvironmentConfig};

export const ProjectEnvironmentSection = withFieldGroup({
  defaultValues: {projectId: '', environment: ''},
  props: {} as {environment?: EnvironmentConfig; step?: number},
  render: ({group, environment, step}) => (
    <Container>
      <FormSection
        step={step}
        title={t('Choose the Project and Environment')}
        description={t('This is where issues will be created.')}
      >
        <Flex gap="md">
          <ProjectField form={group} fields={{projectId: 'projectId'}} />
          <EnvironmentField
            form={group}
            fields={{environment: 'environment'}}
            {...environment}
          />
        </Flex>
      </FormSection>
    </Container>
  ),
});
