import {z} from 'zod';

import {ProjectAvatar} from '@sentry/scraps/avatar';
import {withFieldGroup} from '@sentry/scraps/form';
import {Container} from '@sentry/scraps/layout';
import type {SelectValue} from '@sentry/scraps/select';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';
import {hasDetectorWriteAccess} from 'sentry/views/detectors/utils/permissions';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

import {GroupedSelect} from './groupedSelect';
import {useDetectorFormProject} from './useDetectorFormProject';

export const ProjectField = withFieldGroup({
  defaultValues: {projectId: ''},
  render: function ProjectField({group}) {
    const organization = useOrganization();
    const {projects, fetching} = useProjects();
    const {detectorType, detector} = useDetectorFormContext();
    const project = useDetectorFormProject();
    const canEditDetector = useCanEditDetector({projectId: project.id, detectorType});
    const isEditing = Boolean(detector);
    const selectableProjects = isEditing
      ? projects
      : projects.filter(candidate =>
          hasDetectorWriteAccess({organization, project: candidate})
        );
    const myProjects: Array<SelectValue<string>> = [];
    const allProjects: Array<SelectValue<string>> = [];

    for (const candidate of selectableProjects) {
      const option = {
        value: candidate.id,
        label: candidate.slug,
        leadingItems: <ProjectAvatar project={candidate} size={20} />,
      };
      (candidate.isMember ? myProjects : allProjects).push(option);
    }

    return (
      <Container flex={1} maxWidth="260px" minWidth={0}>
        <group.AppField
          name="projectId"
          validators={{
            onDynamic: canEditDetector
              ? z.string().min(1, t('Select a project'))
              : () => ({
                  message: t(
                    'You do not have permission to create or edit monitors in this project'
                  ),
                }),
          }}
        >
          {field => (
            <field.Layout.Stack label={t('Project')} required>
              <field.Base<HTMLInputElement>
                disabled={
                  isEditing
                    ? t("A monitor's project can't be changed after it's been created.")
                    : fetching
                }
              >
                {(fieldProps, {indicator}) => (
                  <GroupedSelect
                    {...fieldProps}
                    indicator={indicator}
                    aria-label={t('Select Project')}
                    placeholder={t('Project')}
                    size="sm"
                    value={field.state.value}
                    onChange={value => field.handleChange(value ?? '')}
                    options={[
                      {label: t('My Projects'), options: myProjects},
                      {label: t('All Projects'), options: allProjects},
                    ]}
                  />
                )}
              </field.Base>
            </field.Layout.Stack>
          )}
        </group.AppField>
      </Container>
    );
  },
});
