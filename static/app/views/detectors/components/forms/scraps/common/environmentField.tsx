import {useState} from 'react';
import {z} from 'zod';

import {withFieldGroup} from '@sentry/scraps/form';
import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

import {useDetectorFormProject} from './useDetectorFormProject';

export interface EnvironmentConfig {
  includeAllEnvironments?: boolean;
  required?: boolean;
}

export const EnvironmentField = withFieldGroup({
  defaultValues: {environment: ''},
  props: {} as EnvironmentConfig,
  render: function EnvironmentField({group, includeAllEnvironments = true, required}) {
    const project = useDetectorFormProject();
    const [newEnvironment, setNewEnvironment] = useState<string>();

    const environments = new Set(project.environments);
    if (newEnvironment) {
      environments.add(newEnvironment);
    }
    const options = Array.from(environments, environment => ({
      value: environment,
      label: environment,
    }));

    if (includeAllEnvironments) {
      options.unshift({value: '', label: t('All Environments')});
    }

    return (
      <Container flex={1} maxWidth="260px" minWidth={0}>
        <group.AppField
          name="environment"
          validators={
            required
              ? {onDynamic: z.string().min(1, t('Select an environment'))}
              : undefined
          }
        >
          {field => (
            <field.Layout.Stack label={t('Environment')} required={required}>
              <field.Select<string | null>
                aria-label={t('Select Environment')}
                size="sm"
                placeholder={t('Environment')}
                options={
                  field.state.value && !environments.has(field.state.value)
                    ? [...options, {value: field.state.value, label: field.state.value}]
                    : options
                }
                value={field.state.value || (includeAllEnvironments ? '' : null)}
                creatable
                onCreateOption={environment => {
                  setNewEnvironment(environment);
                  field.handleChange(environment);
                }}
                onChange={value => field.handleChange(value ?? '')}
              />
            </field.Layout.Stack>
          )}
        </group.AppField>
      </Container>
    );
  },
});
