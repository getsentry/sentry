import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useReducer,
  type Dispatch,
  type Reducer,
} from 'react';

import {
  FoldSectionContext,
  type FoldSectionAction,
  type FoldSectionState,
  type SectionConfig,
} from 'sentry/components/foldSection/sectionContext';
import type {FoldSectionKey} from 'sentry/components/foldSection/sectionKey';

import type {DetectorDetails} from './sidebar/detectorDetails';

/**
 * Where issue details is scrolled. `page` scrolls with the page below the top
 * bar, while `pane` scrolls inside its own container (e.g. a preview pane).
 */
export type IssueDetailsScrollContext = 'page' | 'pane';

interface IssueDetailsContextType extends IssueDetailsState {
  dispatch: Dispatch<IssueDetailsActions>;
  /**
   * Determines where sticky headers stick. When `pane`, they stick to the top
   * of the scroll container rather than below the top bar.
   */
  scrollContext: IssueDetailsScrollContext;
}

const initialState: IssueDetailsState = {
  sectionData: {},
  detectorDetails: {},
  eventNavigationHeight: 0,
  isSidebarOpen: true,
  eventCount: 0,
  navScrollMargin: 0,
};

export const IssueDetailsContext = createContext<IssueDetailsContextType>({
  ...initialState,
  scrollContext: 'page',
  dispatch: () => {},
});

export function useIssueDetails() {
  return useContext(IssueDetailsContext);
}

interface IssueDetailsState extends FoldSectionState {
  /**
   * Detector details for the current issue
   */
  detectorDetails: DetectorDetails;
  /**
   * Allows updating the event count based on the date/time/environment filters.
   */
  eventCount: number;
  /**
   * Height of the sticky issue event navigation. Used to stack the event title below it.
   */
  eventNavigationHeight: number;
  /**
   * Controls whether the sidebar is open.
   */
  isSidebarOpen: boolean;
}

type UpdateNavScrollMarginAction = {margin: number; type: 'UPDATE_NAV_SCROLL_MARGIN'};

type UpdateEventCountAction = {count: number; type: 'UPDATE_EVENT_COUNT'};

type UpdateEventNavigationHeightAction = {
  height: number;
  type: 'UPDATE_EVENT_NAVIGATION_HEIGHT';
};

type UpdateSidebarAction = {isOpen: boolean; type: 'UPDATE_SIDEBAR_STATE'};

type UpdateDetectorDetailsAction = {
  detectorDetails: DetectorDetails;
  type: 'UPDATE_DETECTOR_DETAILS';
};

type IssueDetailsActions =
  | FoldSectionAction
  | UpdateNavScrollMarginAction
  | UpdateEventCountAction
  | UpdateEventNavigationHeightAction
  | UpdateSidebarAction
  | UpdateDetectorDetailsAction;

function updateEventSection(
  state: IssueDetailsState,
  sectionKey: FoldSectionKey,
  updatedConfig: Partial<SectionConfig>
): IssueDetailsState {
  const existingConfig = state.sectionData[sectionKey] ?? {key: sectionKey};
  const nextState: IssueDetailsState = {
    ...state,
    sectionData: {
      ...state.sectionData,
      [sectionKey]: {...existingConfig, ...updatedConfig},
    },
  };
  return nextState;
}

/**
 * If trying to use the current state of the issue/event page, you likely want to use
 * `useIssueDetails` instead. This hook is just meant to create state for the provider.
 */
export function IssueDetailsContextProvider({
  children,
  scrollContext = 'page',
}: {
  children: React.ReactNode;
  scrollContext?: IssueDetailsScrollContext;
}) {
  const reducer: Reducer<IssueDetailsState, IssueDetailsActions> = useCallback(
    (state, action): IssueDetailsState => {
      switch (action.type) {
        case 'UPDATE_SIDEBAR_STATE':
          return {...state, isSidebarOpen: action.isOpen};
        case 'UPDATE_NAV_SCROLL_MARGIN':
          return {...state, navScrollMargin: action.margin};
        case 'UPDATE_EVENT_SECTION':
          return updateEventSection(state, action.key, action.config ?? {});
        case 'UPDATE_EVENT_COUNT':
          return {...state, eventCount: action.count};
        case 'UPDATE_EVENT_NAVIGATION_HEIGHT':
          return state.eventNavigationHeight === action.height
            ? state
            : {...state, eventNavigationHeight: action.height};
        case 'UPDATE_DETECTOR_DETAILS':
          return {...state, detectorDetails: action.detectorDetails};
        case 'REMOVE_EVENT_SECTION': {
          // oxlint-disable-next-line react/todo
          const {[action.key]: _removed, ...remainingSections} = state.sectionData;
          return {...state, sectionData: remainingSections};
        }
        default:
          return state;
      }
    },
    []
  );

  const [issueDetails, dispatch] = useReducer(reducer, initialState);

  const value = useMemo(
    () => ({...issueDetails, scrollContext, dispatch}),
    [issueDetails, scrollContext, dispatch]
  );

  return (
    <IssueDetailsContext value={value}>
      <FoldSectionContext value={value}>{children}</FoldSectionContext>
    </IssueDetailsContext>
  );
}
