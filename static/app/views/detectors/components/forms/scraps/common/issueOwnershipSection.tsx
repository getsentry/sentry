import {useMemo} from 'react';

import {withFieldGroup} from '@sentry/scraps/form';
import {Container as ControlContainer, Stack} from '@sentry/scraps/layout';
import {Select} from '@sentry/scraps/select';

import {MarkdownTextArea} from 'sentry/components/markdownTextArea';
import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import {useOwnerOptions} from 'sentry/utils/useOwnerOptions';
import {useOwners} from 'sentry/utils/useOwners';

import {useDetectorFormProject} from './useDetectorFormProject';

function OwnerSelect({
  owner,
  onChange,
  ...props
}: Omit<React.ComponentProps<'input'>, 'onChange'> & {
  onChange: (value: string) => void;
  owner: string;
}) {
  const project = useDetectorFormProject();
  const currentValue = useMemo(() => (owner ? [owner] : undefined), [owner]);
  const {teams, members, fetching, onTeamSearch, onMemberSearch} = useOwners({
    currentValue,
  });
  const options = useOwnerOptions({
    teams,
    members,
    avatarProps: {size: 20},
    memberOfProjectSlugs: [project.slug],
  });

  return (
    <Select
      id={props.id}
      name={props.name}
      aria-invalid={props['aria-invalid'] === true}
      aria-describedby={props['aria-describedby']}
      inputRef={props.ref}
      onBlur={props.onBlur}
      disabled={props.disabled}
      placeholder={t('Select a member or team')}
      clearable
      value={owner || null}
      onChange={option => onChange(option?.value ?? '')}
      onInputChange={value => {
        onMemberSearch(value);
        onTeamSearch(value);
      }}
      isLoading={fetching}
      options={options}
    />
  );
}

export const IssueOwnershipSection = withFieldGroup({
  defaultValues: {projectId: '', owner: '', description: null as string | null},
  props: {} as {step?: number},
  render: ({group, step}) => (
    <Container>
      <FormSection step={step} title={t('Issue Ownership')}>
        <Stack gap="lg">
          <group.AppField name="owner">
            {field => (
              <field.Layout.Row
                label={t('Assign')}
                hintText={t(
                  'Sentry will assign issues detected by this monitor to this individual or team.'
                )}
              >
                <field.Base<HTMLInputElement>>
                  {props => (
                    <ControlContainer flex={1} minWidth={0}>
                      <OwnerSelect
                        {...props}
                        owner={field.state.value}
                        onChange={field.handleChange}
                      />
                    </ControlContainer>
                  )}
                </field.Base>
              </field.Layout.Row>
            )}
          </group.AppField>
          <group.AppField name="description">
            {field => (
              <field.Layout.Stack
                label={t('Describe')}
                hintText={t(
                  'Add any additional context about this monitor for other team members.'
                )}
              >
                <field.Base<HTMLTextAreaElement>>
                  {props => (
                    <ControlContainer flex={1} minWidth={0}>
                      <MarkdownTextArea
                        {...props}
                        aria-label={t('description')}
                        value={field.state.value ?? ''}
                        onChange={event => field.handleChange(event.target.value)}
                        placeholder={t(
                          'Example monitor description\n\nTo debug follow these steps:\n1. \u2026\n2. \u2026\n3. \u2026'
                        )}
                      />
                    </ControlContainer>
                  )}
                </field.Base>
              </field.Layout.Stack>
            )}
          </group.AppField>
        </Stack>
      </FormSection>
    </Container>
  ),
});
