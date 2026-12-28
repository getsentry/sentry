import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useReducer,
  type Dispatch,
  type Reducer,
} from 'react';

import type {DetectorDetails} from './sidebar/detectorDetails';

export const enum SectionKey {
  /**
   * Trace timeline or linked error
   */
  TRACE = 'trace',

  USER_FEEDBACK = 'user-feedback',
  SEER = 'seer',
  EXTERNAL_ISSUES = 'external-issues',
  PEOPLE = 'people',
  ACTIVITY = 'activity',

  UPTIME = 'uptime', // Only Uptime issues
  ASSERTIONS = 'assertions', // Only Uptime issues
  DOWNTIME = 'downtime',
  CRON_TIMELINE = 'cron-timeline', // Only Cron issues
  HIGHLIGHTS = 'highlights',
  RESOURCES = 'resources', // Position controlled by flag

  EXCEPTION = 'exception',
  GPU_CRASH_REPORT = 'gpu-crash-report',
  STACKTRACE = 'stacktrace',
  CHAINED_EXCEPTION = 'chained-exception',
  THREADS = 'threads',
  SPANS = 'spans',
  EVIDENCE = 'evidence',
  SESSION_HEALTH_SESSIONS = 'session-health-sessions',
  MESSAGE = 'message',

  SUSPECT_ROOT_CAUSE = 'suspect-root-cause',

  SPAN_EVIDENCE = 'span-evidence',
  HYDRATION_DIFF = 'hydration-diff',
  REPLAY = 'replay',

  CSP = 'csp',
  TEMPLATE = 'template',

  BREADCRUMBS = 'breadcrumbs',
  LOGS = 'logs',
  METRICS = 'metrics',
  SPAN_ATTRIBUTES = 'span-attributes',
  /**
   * Also called images loaded
   */
  DEBUGMETA = 'debugmeta',
  PROGUARD = 'proguard',
  REQUEST = 'request',

  TAGS = 'tags',
  SCREENSHOT = 'screenshot',
  FEATURE_FLAGS = 'feature-flags',

  CONTEXTS = 'contexts',
  EXTRA = 'extra',
  PACKAGES = 'packages',
  VIEW_HIERARCHY = 'view-hierarchy',
  FLAMEGRAPH_ATTACHMENT = 'flamegraph-attachment',
  ATTACHMENTS = 'attachments',
  SDK = 'sdk',
  GROUPING_INFO = 'grouping-info',
  PROCESSING_ERROR = 'processing-error',
  CONFIGURATION_PROBLEM = 'configuration-problem',
  CONFIGURATION_TROUBLESHOOTING = 'configuration-troubleshooting',
  RRWEB = 'rrweb', // Legacy integration prior to replays

  MERGED_ISSUES = 'merged',
  SIMILAR_ISSUES = 'similar',

  REGRESSION_SUMMARY = 'regression-summary',
  REGRESSION_BREAKPOINT_CHART = 'regression-breakpoint-chart',
  REGRESSION_FLAMEGRAPH = 'regression-flamegraph',
  REGRESSION_PROFILE_COMPARISON = 'regression-profile-comparison',
  REGRESSION_EVENT_COMPARISON = 'regression-event-comparison',
  REGRESSION_POTENTIAL_CAUSES = 'regression-potential-causes',
  REGRESSION_AFFECTED_TRANSACTIONS = 'regression-affected-transactions',

  AI_INPUT = 'ai-input',
  AI_OUTPUT = 'ai-output',

  MCP_INPUT = 'mcp-input',
  MCP_OUTPUT = 'mcp-output',

  SPAN_LINKS = 'span-links',

  INSIGHT_DIFF = 'insight-diff',
  XRAY_DIFF = 'xray-diff',

  PROFILE_PREVIEW = 'profile-preview',
  STACKTRACE_FLAMEGRAPH = 'stacktrace-flamegraph',
}

export type FoldSectionKey = SectionKey | string;

/**
 * This can be extended to create shared state for each section.
 * For example, if we needed to know the number of context cards we're rendering,
 * the <ContextDataSection /> can update the config for other components to read from.
 */
export interface SectionConfig {
  key: FoldSectionKey;
  initialCollapse?: boolean;
}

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

interface IssueDetailsState {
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
  /**
   * The margin to add to the 'Jump To' nav (accounts for the main app sidebar on small screen sizes).
   */
  navScrollMargin: number;
  /**
   * Controls the state of each section.
   */
  sectionData: Partial<Record<FoldSectionKey, SectionConfig>>;
}

type UpdateEventSectionAction = {
  key: FoldSectionKey;
  type: 'UPDATE_EVENT_SECTION';
  config?: Partial<SectionConfig>;
};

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

type RemoveEventSectionAction = {key: FoldSectionKey; type: 'REMOVE_EVENT_SECTION'};

type IssueDetailsActions =
  | UpdateEventSectionAction
  | UpdateNavScrollMarginAction
  | UpdateEventCountAction
  | UpdateEventNavigationHeightAction
  | UpdateSidebarAction
  | UpdateDetectorDetailsAction
  | RemoveEventSectionAction;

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

  return <IssueDetailsContext value={value}>{children}</IssueDetailsContext>;
}
