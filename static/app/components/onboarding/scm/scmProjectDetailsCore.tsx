import {withForm} from '@sentry/scraps/form';
import {Container, Grid} from '@sentry/scraps/layout';

import {TeamSelector} from 'sentry/components/teamSelector';
import {t} from 'sentry/locale';
import type {Team} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {slugify} from 'sentry/utils/slugify';
import {useOrganization} from 'sentry/utils/useOrganization';

import {SCM_PROJECT_DETAILS_DEFAULT_VALUES} from './scmProjectDetailsForm';

interface ScmProjectDetailsCoreProps {
  defaultProjectName: string;
  defaultTeamSlug: string | undefined;
  /** Hides the team field for a no-access member (see useScmProjectDetails). */
  isOrgMemberWithNoAccess: boolean;
}

/**
 * Project name and team fields for SCM-first project creation. Alert frequency
 * is rendered separately by `ScmAlertFrequencySection`. Until the user edits
 * them, the fields show the derived defaults, `defaultProjectName` and
 * `defaultTeamSlug`.
 */
export const ScmProjectDetailsCore = withForm({
  defaultValues: SCM_PROJECT_DETAILS_DEFAULT_VALUES,
  props: {} as ScmProjectDetailsCoreProps,
  render: function ScmProjectDetailsCoreRender({
    form,
    defaultProjectName,
    defaultTeamSlug,
    isOrgMemberWithNoAccess,
  }) {
    const organization = useOrganization();

    return (
      <Grid width="100%" columns={{zero: '1fr', '3xl': '1fr 1fr'}} gap="xl">
        <form.AppField
          name="projectName"
          listeners={{
            onBlur: ({value}) => {
              if (value !== undefined) {
                trackAnalytics('project_creation.project_details_name_edited', {
                  organization,
                  custom: value !== defaultProjectName,
                  variant: 'scm',
                });
              }
            },
          }}
        >
          {field => (
            <field.Layout.Stack
              label={t('Project name')}
              hintText={t('Slug used in URLs and SDK config')}
              required
            >
              <field.Input
                placeholder={t('project-name')}
                value={field.state.value ?? defaultProjectName}
                onChange={value => field.handleChange(slugify(value))}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>

        {isOrgMemberWithNoAccess ? null : (
          <form.AppField
            name="teamSlug"
            validators={{
              onDynamic: ({value}) =>
                (value ?? defaultTeamSlug)
                  ? undefined
                  : {message: t('Please select a team')},
            }}
          >
            {field => (
              <field.Layout.Stack
                label={t('Team')}
                hintText={t('This team can access the project and receive alerts')}
                required
              >
                <field.Base<HTMLInputElement>>
                  {({ref, ...baseProps}) => (
                    <Container flex={1} minWidth={0}>
                      <TeamSelector
                        {...baseProps}
                        inputRef={ref}
                        allowCreate
                        clearable={false}
                        placeholder={t('Select a Team')}
                        teamFilter={(team: Team) => team.access.includes('team:admin')}
                        value={field.state.value ?? defaultTeamSlug ?? null}
                        onChange={({value}: {value: string}) => {
                          field.handleChange(value);
                          trackAnalytics(
                            'project_creation.project_details_team_selected',
                            {organization, team: value, variant: 'scm'}
                          );
                        }}
                      />
                    </Container>
                  )}
                </field.Base>
              </field.Layout.Stack>
            )}
          </form.AppField>
        )}
      </Grid>
    );
  },
});
