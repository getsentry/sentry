import {useMemo} from 'react';

import type {SelectOption, SelectOptionOrSection} from '@sentry/scraps/compactSelect';
import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {useProjects} from 'sentry/utils/useProjects';
import {useConnectedDetectors} from 'sentry/views/automations/hooks/useConnectedDetectors';

import {useAutomationFormContext, useAutomationFormValue} from './context';

export function EnvironmentSelector() {
  const {form} = useAutomationFormContext();
  const value = useAutomationFormValue('environment');
  const allProjects = useAutomationFormValue('allProjects');
  const projectIds = useAutomationFormValue('projectIds');
  const {connectedDetectors} = useConnectedDetectors();
  const {projects, initiallyLoaded: projectsLoaded} = useProjects();

  const options = useMemo<Array<SelectOptionOrSection<string>>>(() => {
    // Project selection overrides saved detector IDs until the form is submitted.
    const selectedProjectIds = new Set(
      projectIds.length
        ? projectIds
        : connectedDetectors.map(detector => detector.projectId)
    );
    const userEnvs = new Set<string>();
    const otherEnvs = new Set<string>();

    projects.forEach(project => {
      if (!allProjects && !selectedProjectIds.has(project.id)) {
        return;
      }
      if (project.isMember) {
        project.environments.forEach(env => userEnvs.add(env));
      } else {
        project.environments.forEach(env => otherEnvs.add(env));
      }
    });

    return [
      {
        key: 'all-environments',
        label: t('All Environments'),
        options: [{value: '', label: t('All Environments')}],
      },
      // Known environments are suggestions; API-configured filters may name any environment.
      ...(value && !userEnvs.has(value) && !otherEnvs.has(value)
        ? [{value, label: value}]
        : []),
      {
        key: 'my-projects',
        label: t('Environments in My Projects'),
        options: setToOptions(userEnvs),
      },
      {
        key: 'other-projects',
        label: t('Other Environments'),
        options: setToOptions(otherEnvs.difference(userEnvs)),
      },
    ];
  }, [allProjects, connectedDetectors, projectIds, projects, value]);

  return (
    <form.AppField name="environment">
      {field => (
        <field.Layout.Stack label={t('Environment')}>
          <Container maxWidth="400px">
            <field.CompactSelect
              options={options}
              search
              disabled={!projectsLoaded}
              sizeLimit={20}
              value={field.state.value ?? ''}
              onChange={selected => field.handleChange(selected || null)}
            />
          </Container>
        </field.Layout.Stack>
      )}
    </form.AppField>
  );
}

const setToOptions = (set: Set<string>): Array<SelectOption<string>> =>
  Array.from(set).map(item => ({value: item, label: item}));
