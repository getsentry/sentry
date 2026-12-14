import {createContext, useContext, type ReactNode} from 'react';

import type {PlatformKey} from 'sentry/types/platform';
import {useProjects} from 'sentry/utils/useProjects';

import {useChecklistSelections} from './checklistContext';
import {getPlatformProducts, type ChecklistProduct} from './getPlatformProducts';
import {pickOnboardingProject, type ProjectPick} from './pickProject';
import {useChecklistScmData} from './useChecklistScmData';

interface ChecklistData {
  /**
   * Products the selected framework supports. Empty until a framework is
   * picked.
   */
  availableProducts: ChecklistProduct[];
  /**
   * Platforms found by the repo scan, best match first. Empty until a scan
   * finishes.
   */
  detectedPlatforms: PlatformKey[];
  /**
   * The project onboarding would use, or the plan to create one. Null while
   * projects load.
   */
  projectPick: ProjectPick | null;
  scm: ReturnType<typeof useChecklistScmData>;
}

const ChecklistDataContext = createContext<ChecklistData | null>(null);

/**
 * Loads the data for every step from the selections made so far. Queries live
 * above the steps because a step reads data that an earlier pick started: the
 * framework step shows the scan of the repo picked in the step before it.
 */
export function ChecklistDataProvider({children}: {children: ReactNode}) {
  const {selections} = useChecklistSelections();
  const {projects, initiallyLoaded} = useProjects();
  const scm = useChecklistScmData({
    providerKey: selections.provider,
    selection: selections.repo,
  });

  const detectedPlatforms =
    scm.selectedScan.status === 'scanned'
      ? scm.selectedScan.detectedPlatforms
          .toSorted((a, b) => b.priority - a.priority)
          .map(detected => detected.platform)
      : [];

  const value: ChecklistData = {
    projectPick: initiallyLoaded ? pickOnboardingProject(projects) : null,
    scm,
    detectedPlatforms,
    availableProducts: selections.platform
      ? getPlatformProducts(selections.platform)
      : [],
  };

  return <ChecklistDataContext value={value}>{children}</ChecklistDataContext>;
}

export function useChecklistData() {
  const context = useContext(ChecklistDataContext);
  if (!context) {
    throw new Error('useChecklistData must be used inside ChecklistDataProvider');
  }
  return context;
}
