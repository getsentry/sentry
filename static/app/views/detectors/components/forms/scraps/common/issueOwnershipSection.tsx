import {useMemo} from 'react';

import {useStore, withFieldGroup} from '@sentry/scraps/form';
import {Container as ControlContainer, Stack} from '@sentry/scraps/layout';

import {MarkdownTextArea} from 'sentry/components/markdownTextArea';
import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import {useOwnerOptions} from 'sentry/utils/useOwnerOptions';
import {useOwners} from 'sentry/utils/useOwners';

import {GroupedSelect} from './groupedSelect';
import {useDetectorFormProject} from './useDetectorFormProject';

export const IssueOwnershipSection = withFieldGroup({
  defaultValues: {projectId: '', owner: '', description: null as string | null},
  props: {} as {step?: number},
  render: function IssueOwnershipSection({group, step}) {
    const project = useDetectorFormProject();
    const owner = useStore(group.store, state => state.values.owner);
    const currentValue = useMemo(() => (owner ? [owner] : undefined), [owner]);
    const {teams, members, fetching, onTeamSearch, onMemberSearch} = useOwners({
      currentValue,
    });
    const ownerOptions = useOwnerOptions({
      teams,
      members,
      avatarProps: {size: 20},
      memberOfProjectSlugs: [project.slug],
    });

    return (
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
                    {(fieldProps, {indicator}) => (
                      <GroupedSelect
                        {...fieldProps}
                        indicator={indicator}
                        placeholder={t('Select a member or team')}
                        clearable
                        isLoading={fetching}
                        options={ownerOptions}
                        value={field.state.value || null}
                        onChange={value => field.handleChange(value ?? '')}
                        onInputChange={value => {
                          onMemberSearch(value);
                          onTeamSearch(value);
                        }}
                      />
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
                            'Example monitor description\n\nTo debug follow these steps:\n1. …\n2. …\n3. …'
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
    );
  },
});
