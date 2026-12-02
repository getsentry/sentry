import {z} from 'zod';

import {ProjectAvatar} from '@sentry/scraps/avatar';
import {withFieldGroup} from '@sentry/scraps/form';
import {Container} from '@sentry/scraps/layout';
import type {SelectValue} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';
import {hasDetectorWriteAccess} from 'sentry/views/detectors/utils/permissions';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

import {useDetectorFormProject} from './useDetectorFormProject';

function ProjectValue({option}: {option: SelectValue<string>}) {
  return (
    <Text ellipsis variant="inherit">
      {option.label}
    </Text>
  );
}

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
    const selectedProject = selectableProjects.find(
      candidate => candidate.id === project.id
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
              <field.Select<string>
                aria-label={t('Select Project')}
                placeholder={t('Project')}
                size="sm"
                virtualized={selectableProjects.length > 50}
                disabled={
                  isEditing
                    ? t("A monitor's project can't be changed after it's been created.")
                    : fetching
                }
                controlLeadingItems={
                  selectedProject ? (
                    <Container paddingLeft="lg" flexShrink={0}>
                      <ProjectAvatar project={selectedProject} size={20} />
                    </Container>
                  ) : undefined
                }
                components={{Value: ProjectValue}}
                value={field.state.value}
                onChange={field.handleChange}
                options={[
                  {label: t('My Projects'), options: myProjects},
                  {label: t('All Projects'), options: allProjects},
                ]}
              />
            </field.Layout.Stack>
          )}
        </group.AppField>
      </Container>
    );
  },
});
