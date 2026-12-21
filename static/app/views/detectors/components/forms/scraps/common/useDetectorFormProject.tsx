import {createContext, useContext} from 'react';

import {useStore} from '@sentry/scraps/form';

import type {Project} from 'sentry/types/project';
import {useProjects} from 'sentry/utils/useProjects';
import type {
  DetectorBaseValues,
  DetectorForm,
} from 'sentry/views/detectors/components/forms/detectorForm';

const DetectorProjectIdContext = createContext<string | null>(null);

export function DetectorFormProjectProvider<T extends DetectorBaseValues>({
  children,
  form,
}: {
  children: React.ReactNode;
  form: DetectorForm<T>;
}) {
  const projectId = useStore(form.store, state => state.values.projectId);
  return (
    <DetectorProjectIdContext.Provider value={projectId}>
      {children}
    </DetectorProjectIdContext.Provider>
  );
}

export function useDetectorFormProject(): Project {
  const projectId = useContext(DetectorProjectIdContext);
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
