import {useContext, useState} from 'react';
import styled from '@emotion/styled';
import type {DistributedPick} from 'type-fest';

import {SelectField} from 'sentry/components/forms/fields/selectField';
import {FormContext} from 'sentry/components/forms/formContext';
import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import {t} from 'sentry/locale';
import {useProjects} from 'sentry/utils/useProjects';

type SelectProps = React.ComponentProps<typeof SelectField>;
type LinkedSelectProps =
  | 'menuFooter'
  | 'menuPortalTarget'
  | 'openMenuOnFocus'
  | 'searchable';
type EnvironmentSelectProps = Partial<Omit<SelectProps, LinkedSelectProps>> &
  DistributedPick<SelectProps, LinkedSelectProps>;

export interface EnvironmentConfig {
  fieldProps?: EnvironmentSelectProps;
  includeAllEnvironments?: boolean;
}

type EnvironmentFieldProps = EnvironmentSelectProps & {includeAllEnvironments?: boolean};

const ENV_FIELD_NAME = 'environment';

export function EnvironmentField({
  includeAllEnvironments = true,
  ...props
}: EnvironmentFieldProps) {
  const {projects} = useProjects();
  const projectId = useFormField<string>('projectId')!;
  const formContext = useContext(FormContext);

  const [newEnvironment, setNewEnvironment] = useState<string | undefined>(undefined);

  const environments = projects.find(p => p.id === projectId)?.environments ?? [];

  const options = [
    ...(includeAllEnvironments ? [{value: '', label: t('All Environments')}] : []),
    ...(newEnvironment ? [{value: newEnvironment, label: newEnvironment}] : []),
    ...(environments?.map(environment => ({value: environment, label: environment})) ??
      []),
  ];

  return (
    <StyledEnvironmentField
      options={options}
      inline={false}
      flexibleControlStateSize
      stacked
      name={ENV_FIELD_NAME}
      label={t('Environment')}
      placeholder={t('Environment')}
      aria-label={t('Select Environment')}
      size="sm"
      creatable
      onCreateOption={env => {
        setNewEnvironment(env);
        formContext.form?.setValue(ENV_FIELD_NAME, env);
      }}
      {...props}
    />
  );
}

const StyledEnvironmentField = styled(SelectField)`
  flex-grow: 1;
  max-width: 260px;
  padding: 0;
`;
