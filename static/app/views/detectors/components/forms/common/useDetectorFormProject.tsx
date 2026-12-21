import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import type {Project} from 'sentry/types/project';
import {useProjects} from 'sentry/utils/useProjects';

/**
 * Looks up the form's selected project, shared by both form systems.
 */
export function useProjectById(projectId: string | null | undefined): Project {
  const {projects} = useProjects();
  const project = projects.find(candidate => candidate.id === projectId);
  // There's a top-level spinner when projects are loading, and you can't select a
  // project that's not in the ProjectStore, so this should never happen.
  if (!project) {
    throw new Error(
      `useDetectorFormProject: no project found for projectId "${projectId}"`
    );
  }
  return project;
}

/**
 * Remove once all detector forms have migrated to the new form system.
 */
export function useDetectorFormProject(): Project {
  return useProjectById(useFormField<string>('projectId'));
}
