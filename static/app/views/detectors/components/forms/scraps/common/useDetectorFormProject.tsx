import {createContext, useContext} from 'react';

import {useStore} from '@sentry/scraps/form';

import type {Project} from 'sentry/types/project';
import {useProjectById} from 'sentry/views/detectors/components/forms/common/useDetectorFormProject';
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
  return useProjectById(useContext(DetectorProjectIdContext));
}
