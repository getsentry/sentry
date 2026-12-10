import {createContext, useContext, type Dispatch} from 'react';

import type {FoldSectionKey} from './sectionKey';

/**
 * This can be extended to create shared state for each section.
 * For example, if we needed to know the number of context cards we're rendering,
 * the <ContextDataSection /> can update the config for other components to read from.
 */
export interface SectionConfig {
  key: FoldSectionKey;
  initialCollapse?: boolean;
}

export interface FoldSectionState {
  navScrollMargin: number;
  sectionData: Partial<Record<FoldSectionKey, SectionConfig>>;
}

type UpdateEventSectionAction = {
  key: FoldSectionKey;
  type: 'UPDATE_EVENT_SECTION';
  config?: Partial<SectionConfig>;
};

type RemoveEventSectionAction = {key: FoldSectionKey; type: 'REMOVE_EVENT_SECTION'};

export type FoldSectionAction = UpdateEventSectionAction | RemoveEventSectionAction;

export const FoldSectionContext = createContext<
  FoldSectionState & {dispatch: Dispatch<FoldSectionAction>}
>({sectionData: {}, navScrollMargin: 0, dispatch: () => {}});

export function useFoldSectionContext() {
  return useContext(FoldSectionContext);
}
