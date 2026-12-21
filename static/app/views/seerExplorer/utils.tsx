import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  type ReactNode,
  type RefObject,
} from 'react';
import {useMatches} from 'react-router';
import {useTheme} from '@emotion/react';

import {useMedia} from '@sentry/scraps/useMedia';

import type {UseFeedbackOptions} from 'sentry/components/feedbackButton/useFeedbackSDKIntegration';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';
import {isUUID} from 'sentry/utils/string/isUUID';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {getConversationsUrlForExternalUse} from 'sentry/views/explore/conversations/utils/urlParams';

import {getStringArray, getText, parseToolArgs, type ToolParams} from './toolParams';
import type {
  Artifact,
  Block,
  SeerExplorerRunId,
  SeerExplorerResponse,
  SeerExplorerSidebarPosition,
  ToolLink,
} from './types';

/**
 * Tool formatter function type.
 * Takes parsed args, loading state, and optional tool link metadata.
 * Implement one for each tool that needs custom display.
 */
type ToolFormatter = (
  args: ToolParams,
  isLoading: boolean,
  toolLinkParams?: ToolParams | null
) => string;

export const seerExplorerApiOptions = (
  orgSlug: string,
  runId: SeerExplorerRunId | null
) =>
  runId
    ? apiOptions.as<SeerExplorerResponse>()(
        '/organizations/$organizationIdOrSlug/seer/explorer-chat/$runId/',
        {path: {organizationIdOrSlug: orgSlug, runId: String(runId)}, staleTime: 0}
      )
    : apiOptions.as<SeerExplorerResponse>()(
        '/organizations/$organizationIdOrSlug/seer/explorer-chat/',
        {path: {organizationIdOrSlug: orgSlug}, staleTime: 0}
      );

export const makeSeerExplorerQueryKey = (
  orgSlug: string,
  runId: SeerExplorerRunId | null
) => seerExplorerApiOptions(orgSlug, runId).queryKey;

function getIssueArgs(args: ToolParams) {
  return {
    issue_id: getText(args.issue_id),
    event_id: getText(args.event_id),
    start: getText(args.start),
    end: getText(args.end),
  };
}

/**
 * Registry of custom tool formatters.
 * Add new tools here to customize their display.
 */
export const TOOL_FORMATTERS: Record<string, ToolFormatter> = {
  telemetry_index_list_nodes: (args, isLoading) => {
    const keyword = getText(args.keyword) || 'items';
    return isLoading ? `Scanning for ${keyword}...` : `Scanned for ${keyword}`;
  },

  telemetry_index_dependencies: (args, isLoading) => {
    const title = getText(args.title) || 'item';
    return isLoading ? `Tracing the flow of ${title}...` : `Traced the flow of ${title}`;
  },

  google_search: (args, isLoading) => {
    const question = getText(args.question) || 'query';
    return isLoading ? `Googling '${question}'...` : `Googled '${question}'`;
  },

  telemetry_live_search: (args, isLoading, resultMetadata) => {
    const question = getText(args.question) || 'data';
    const dataset = args.dataset || 'spans';
    const projectSlugs = getStringArray(args.project_slugs).filter(Boolean);

    const projectInfo = projectSlugs.length > 0 ? ` in ${projectSlugs.join(', ')}` : '';

    if (dataset === 'issues') {
      return isLoading
        ? `Searching for issues${projectInfo}: '${question}'...`
        : `Searched for issues${projectInfo}: '${question}'`;
    }

    if (dataset === 'errors') {
      return isLoading
        ? `Searching for errors${projectInfo}: '${question}'...`
        : `Searched for errors${projectInfo}: '${question}'`;
    }

    if (dataset === 'logs') {
      return isLoading
        ? `Querying logs${projectInfo}: '${question}'...`
        : `Queried logs${projectInfo}: '${question}'`;
    }

    if (dataset === 'metrics' || dataset === 'tracemetrics') {
      return isLoading
        ? `Querying metrics${projectInfo}: '${question}'...`
        : `Queried metrics${projectInfo}: '${question}'`;
    }

    // Default to spans dataset
    return isLoading
      ? `Querying spans${projectInfo}: '${question}'...`
      : resultMetadata?.mode === 'traces'
        ? `Queried traces${projectInfo}: '${question}'...`
        : `Queried spans${projectInfo}: '${question}'`;
  },

  get_trace_waterfall: (args, isLoading) => {
    const traceId = getText(args.trace_id);
    const spanId = getText(args.span_id);
    if (spanId) {
      return isLoading
        ? `Digging into span ${spanId.slice(0, 8)}...`
        : `Dug into span ${spanId.slice(0, 8)}`;
    }
    return isLoading
      ? `Viewing waterfall for trace ${traceId.slice(0, 8)}...`
      : `Viewed waterfall for trace ${traceId.slice(0, 8)}`;
  },

  get_issue_details: (args, isLoading, resultMetadata) => {
    const {issue_id, start, end, event_id} = getIssueArgs(args);

    if (event_id) {
      // For backwards compatibility. event_id arg only present in an older version (issue_and_event_details)
      return isLoading
        ? `Analyzing event ${event_id.slice(0, 8)}...`
        : `Analyzed event ${event_id.slice(0, 8)}`;
    }

    if (issue_id) {
      const shortId = getText(resultMetadata?.short_id);
      if (start && end) {
        return isLoading
          ? `Inspecting issue ${issue_id} between ${start} to ${end}...`
          : `Inspected issue ${shortId || issue_id} between ${start} to ${end}`;
      }
      return isLoading
        ? `Inspecting issue ${issue_id}...`
        : `Inspected issue ${shortId || issue_id}`;
    }

    // shouldn't happen (issue_id required)
    return isLoading ? 'Inspecting issue...' : 'Inspected issue';
  },

  get_event_details: (args, isLoading, resultMetadata) => {
    const {event_id, issue_id, start, end} = getIssueArgs(args);

    // event ID mode
    if (event_id) {
      return isLoading
        ? `Analyzing event ${event_id.slice(0, 8)}...`
        : `Analyzed event ${event_id.slice(0, 8)}`;
    }

    // recommended event mode
    if (issue_id) {
      const shortId = getText(resultMetadata?.short_id);
      if (start && end) {
        return isLoading
          ? `Analyzing recommended event for issue ${issue_id}, sampled from ${start} to ${end}...`
          : `Analyzed recommended event for ${shortId || `issue ${issue_id}`}, sampled from ${start} to ${end}`;
      }
      return isLoading
        ? `Analyzing recommended event for issue ${issue_id}...`
        : `Analyzed recommended event for ${shortId || `issue ${issue_id}`}`;
    }

    // shouldn't happen (either event_id or issue_id required)
    return isLoading ? 'Analyzing event...' : 'Analyzed event';
  },

  code_search: (args, isLoading) => {
    const repoName = getText(args.repo_name) || 'repository';
    const mode = args.mode || 'search';
    const path = getText(args.path);
    const pattern = getText(args.pattern);

    switch (mode) {
      case 'read_file':
        if (path) {
          return isLoading
            ? `Reading ${path} from ${repoName}...`
            : `Read ${path} from ${repoName}`;
        }
        return isLoading
          ? `Reading file from ${repoName}...`
          : `Read file from ${repoName}`;

      case 'find_files':
        if (pattern) {
          return isLoading
            ? `Finding files matching '${pattern}' in ${repoName}...`
            : `Found files matching '${pattern}' in ${repoName}`;
        }
        return isLoading
          ? `Finding files in ${repoName}...`
          : `Found files in ${repoName}`;

      case 'search_content':
        if (pattern) {
          return isLoading
            ? `Searching for '${pattern}' in ${repoName}...`
            : `Searched for '${pattern}' in ${repoName}`;
        }
        return isLoading
          ? `Searching code in ${repoName}...`
          : `Searched code in ${repoName}`;

      default:
        return isLoading
          ? `Searching code in ${repoName}...`
          : `Searched code in ${repoName}`;
    }
  },

  git_search: (args, isLoading) => {
    const repoName = getText(args.repo_name) || 'repository';
    const sha = getText(args.sha);
    const filePath = getText(args.file_path);
    const startDate = getText(args.start_date);
    const endDate = getText(args.end_date);

    if (sha) {
      const shortSha = sha.slice(0, 7);
      return isLoading
        ? `Digging up commit ${shortSha} from ${repoName}...`
        : `Dug up commit ${shortSha} from ${repoName}`;
    }

    // Build date range string if dates are provided
    let dateRangeStr = '';
    if (startDate || endDate) {
      if (startDate && endDate) {
        dateRangeStr = ` from ${startDate} to ${endDate}`;
      } else if (startDate) {
        dateRangeStr = ` since ${startDate}`;
      } else if (endDate) {
        dateRangeStr = ` until ${endDate}`;
      }
    }

    if (filePath) {
      return isLoading
        ? `Excavating commits affecting '${filePath}'${dateRangeStr} in ${repoName}...`
        : `Excavated commits affecting '${filePath}'${dateRangeStr} in ${repoName}`;
    }

    return isLoading
      ? `Excavating commit history${dateRangeStr} in ${repoName}...`
      : `Excavated commit history${dateRangeStr} in ${repoName}`;
  },

  get_replay_details: (args, isLoading) => {
    const replayId = getText(args.replay_id);
    const shortReplayId = replayId.slice(0, 8);
    return isLoading
      ? `Watching replay ${shortReplayId}...`
      : `Watched replay ${shortReplayId}`;
  },

  get_profile_flamegraph: (args, isLoading) => {
    const profileId = getText(args.profile_id);
    const shortProfileId = profileId.slice(0, 8);
    return isLoading
      ? `Sampling profile ${shortProfileId}...`
      : `Sampled profile ${shortProfileId}`;
  },

  get_metric_attributes: (args, isLoading) => {
    const metricName = getText(args.metric_name);
    const traceId = getText(args.trace_id);
    const shortTraceId = traceId.slice(0, 8);
    return isLoading
      ? `Double-clicking on metric '${metricName}' in trace ${shortTraceId}...`
      : `Double-clicked on metric '${metricName}' in trace ${shortTraceId}`;
  },

  get_log_attributes: (args, isLoading) => {
    const message = getText(args.log_message_substring);
    const traceId = getText(args.trace_id);
    const shortTraceId = traceId.slice(0, 8);
    return isLoading
      ? `Examining logs matching '*${message.slice(0, 20)}*' in trace ${shortTraceId}...`
      : `Examined logs matching '*${message.slice(0, 20)}*' in trace ${shortTraceId}`;
  },

  code_file_edit: (args, isLoading, toolLinkParams) => {
    const repoName = getText(args.repo_name) || 'repository';
    const path = getText(args.path) || 'file';

    if (toolLinkParams?.empty_results) {
      return `Edit to ${path} in ${repoName} was rejected`;
    }
    if (toolLinkParams?.pending_approval) {
      return `Edit to ${path} in ${repoName} is pending your approval`;
    }
    return isLoading
      ? `Editing ${path} in ${repoName}...`
      : `Edited ${path} in ${repoName}`;
  },

  code_file_write: (args, isLoading, toolLinkParams) => {
    const repoName = getText(args.repo_name) || 'repository';
    const path = getText(args.path) || 'file';
    const content = args.content;

    // Determine action based on content
    const isDelete = content === '';
    const action = isDelete ? 'Delete' : 'Write';
    const actionPast = isDelete ? 'Deleted' : 'Wrote';
    const actionPresent = isDelete ? 'Deleting' : 'Writing';
    const actionPending = isDelete ? 'Delete' : 'Write';

    if (toolLinkParams?.empty_results) {
      return `${action} to ${path} in ${repoName} was rejected`;
    }
    if (toolLinkParams?.pending_approval) {
      return `${actionPending} to ${path} in ${repoName} is pending your approval`;
    }

    return isLoading
      ? `${actionPresent} ${path} in ${repoName}...`
      : `${actionPast} ${path} in ${repoName}`;
  },

  search_sentry_docs: (args, isLoading) => {
    const question = getText(args.question) || 'query';
    return isLoading
      ? `Scouring Sentry docs: '${question}'...`
      : `Scoured Sentry docs: '${question}'`;
  },

  todo_write: (args, isLoading, toolLinkParams) => {
    if (isLoading) {
      const count = Array.isArray(args.todos) ? args.todos.length : 0;
      return count === 1 ? 'Updating todo list...' : `Updating ${count} todos...`;
    }
    // Use the summary from metadata if available
    return getText(toolLinkParams?.summary) || 'Updated todo list';
  },

  ask_user_question: (args, isLoading, toolLinkParams) => {
    const count = Array.isArray(args.questions) ? args.questions.length : 1;
    const questionWord = count === 1 ? 'question' : 'questions';

    // Show pending state when awaiting user response
    if (toolLinkParams?.pending_question) {
      return `Asking ${count} ${questionWord}...`;
    }

    return isLoading
      ? `Asking ${count} ${questionWord}...`
      : `Asked ${count} ${questionWord}`;
  },

  read_file: (args, isLoading) => {
    const repo = getText(args.repo_name) || 'repository';
    const path = getText(args.path) || 'file';
    return isLoading ? `Reading ${path} from ${repo}...` : `Read ${path} from ${repo}`;
  },

  edit_file: (args, isLoading) => {
    const repo = getText(args.repo_name) || 'repository';
    const path = getText(args.path) || 'file';
    return isLoading ? `Editing ${path} in ${repo}...` : `Edited ${path} in ${repo}`;
  },

  write_file: (args, isLoading) => {
    const repo = getText(args.repo_name) || 'repository';
    const path = getText(args.path) || 'file';
    return isLoading ? `Writing ${path} in ${repo}...` : `Wrote ${path} in ${repo}`;
  },

  bash: (args, isLoading) => {
    if (!args.description || typeof args.description !== 'string') {
      return isLoading ? 'Using bash tool' : 'Used bash tool';
    }
    return args.description.charAt(0).toUpperCase() + args.description.slice(1);
  },
};

// Links align with results by index, but results can arrive in a different order than calls.
export function getToolLinksByCallId(
  results: Block['tool_results'],
  links: Block['tool_links']
) {
  const byCallId = new Map<string, ToolLink>();
  results?.forEach((result, idx) => {
    const link = links?.[idx];
    if (result?.tool_call_id && link) {
      byCallId.set(result.tool_call_id, link);
    }
  });
  return byCallId;
}

/**
 * Get display strings for all tool calls in a block.
 * Uses custom formatters from TOOL_FORMATTERS registry, falls back to generic message.
 */
export function getToolsStringFromBlock(
  block: Block,
  toolLinkByCallId = getToolLinksByCallId(block.tool_results, block.tool_links)
): string[] {
  const tools: string[] = [];
  const isLoading = block.loading ?? false;
  const toolCalls = block.message.tool_calls || [];

  for (const tool of toolCalls) {
    const formatter = TOOL_FORMATTERS[tool.function];

    if (formatter) {
      const toolLink = tool.id ? toolLinkByCallId.get(tool.id) : undefined;
      const args = parseToolArgs(tool.args);
      tools.push(formatter(args, isLoading, toolLink?.params));
    } else if (tool.function.startsWith('artifact_write_')) {
      // Handle artifact_write_<artifact_name> tools
      const artifactName = tool.function
        .replace('artifact_write_', '')
        .replace(/_/g, ' ');
      tools.push(
        isLoading
          ? `Submitting ${artifactName} artifact...`
          : `Submitted ${artifactName} artifact`
      );
    } else {
      // Fall back to generic message
      const verb = isLoading ? 'Using' : 'Used';
      tools.push(`${verb} ${tool.function} tool`);
    }
  }

  return tools;
}

/**
 * The route string (normalized path) of the current page, e.g. /issues/:groupId/.
 * Use usePageReferrer for a stable getter, e.g. in effects and callbacks.
 */
export function usePageRouteString(): string {
  const matches = useMatches();
  return getRouteStringFromRoutes({matches});
}

/**
 * Returns a callback to get the route string (normalized path) of the current page for analytics, e.g. /issues/:groupId/.
 * This callback is stable to avoid triggering analytics and re-renders when the location changes.
 */
export function usePageReferrer(): {getPageReferrer: () => string} {
  // Track the normalized path of the current page (e.g. /issues/:groupId/) for analytics.
  const routeString = usePageRouteString();
  const routeStringRef = useRef(routeString);

  useEffect(() => {
    routeStringRef.current = routeString;
  }, [routeString]);

  // Must remain stable.
  const getPageReferrer = useCallback(() => routeStringRef.current, []);

  return {getPageReferrer};
}

const RUN_ID_QUERY_PARAM = 'explorerRunId';
const RESUME_RUN_QUERY_PARAM = 'explorerRunResume';

/** Harness v2 conversation ids, e.g. `conv_4fT9kQ2xLmP8rZ1a`. */
export function isHarnessConversationId(runId: SeerExplorerRunId): runId is string {
  return typeof runId === 'string' && /^conv_[A-Za-z0-9]{16}$/.test(runId);
}

export function parseRunIdParam(value: string): SeerExplorerRunId | null {
  if (/^\d+$/.test(value)) {
    return Number(value);
  }
  if (isHarnessConversationId(value)) {
    return value;
  }
  return isUUID(value) ? value : null;
}

const SeerExplorerDeepLinkParamContext = createContext<RefObject<
  string | undefined
> | null>(null);

/**
 * Holds the last run ID query param value seen by any `useSeerExplorerDeepLink` listener. The
 * listeners mount and remount independently (the provider, the drawer, the sidebar, the popped-out
 * window), so tracking it per listener would make a freshly mounted one treat an already-handled
 * param as a new link, e.g. switching back to the linked run right after starting a new chat.
 */
export function SeerExplorerDeepLinkParamProvider({children}: {children: ReactNode}) {
  const lastSeenParamRef = useRef<string | undefined>(undefined);
  return (
    <SeerExplorerDeepLinkParamContext.Provider value={lastSeenParamRef}>
      {children}
    </SeerExplorerDeepLinkParamContext.Provider>
  );
}

/**
 * useEffect which listens for the run ID query param in the current location and runs a callback
 * whenever its value changes. The param is left in the URL so the link stays shareable and
 * survives a reload.
 *
 * Values seen while disabled are still recorded, so re-enabling (e.g. closing the drawer) doesn't
 * re-open a run that was already handled.
 */
export function useSeerExplorerDeepLink({
  callback,
  enabled = true,
}: {
  callback: (runId: SeerExplorerRunId) => void;
  enabled?: boolean;
}) {
  const location = useLocation();
  const sharedLastSeenParamRef = useContext(SeerExplorerDeepLinkParamContext);
  const ownLastSeenParamRef = useRef<string | undefined>(undefined);
  const lastSeenParamRef = sharedLastSeenParamRef ?? ownLastSeenParamRef;

  useEffect(() => {
    const paramValue = location.query?.[RUN_ID_QUERY_PARAM];
    const value = typeof paramValue === 'string' ? paramValue : undefined;
    if (value === lastSeenParamRef.current) {
      return;
    }
    lastSeenParamRef.current = value;

    if (!enabled || !value) {
      return;
    }

    const runId = parseRunIdParam(value);
    if (runId === null) {
      return;
    }

    callback(runId);
  }, [location, callback, enabled, lastSeenParamRef]);
}

/**
 * Returns a callback that removes the run ID query param from the current URL, if it's there.
 * Pushes a history entry, so browser back returns to the URL with the chat open.
 */
export function useRemoveSeerExplorerRunIdParam() {
  const location = useLocation();
  const navigate = useNavigate();

  return useCallback(() => {
    if (location.query?.[RUN_ID_QUERY_PARAM] === undefined) {
      return;
    }
    // oxlint-disable-next-line react/todo
    const {[RUN_ID_QUERY_PARAM]: _runId, ...restQuery} = location.query;
    navigate({...location, query: restQuery});
  }, [location, navigate]);
}

/**
 * Keeps the run ID query param in sync with the active run, but only when the param is already in
 * the URL (i.e. the page was opened from a chat link). Switching runs rewrites the param; starting
 * a new chat removes it, since there is no run to link to yet.
 */
export function useSyncSeerExplorerRunIdToUrl(runId: SeerExplorerRunId | null) {
  const location = useLocation();
  const navigate = useNavigate();
  const prevRunIdRef = useRef(runId);

  useEffect(() => {
    // Only react to run changes. Syncing on mount would overwrite an incoming deep link with the
    // previously active run before the deep link is handled.
    if (prevRunIdRef.current === runId) {
      return;
    }
    prevRunIdRef.current = runId;

    const paramValue = location.query?.[RUN_ID_QUERY_PARAM];
    if (paramValue === undefined || paramValue === String(runId)) {
      return;
    }

    // Push rather than replace, so the browser back button returns to the previous
    // conversation (the deep link listener switches to it when the param changes).
    // oxlint-disable-next-line react/todo
    const {[RUN_ID_QUERY_PARAM]: _runId, ...restQuery} = location.query ?? {};
    navigate({
      ...location,
      query: runId === null ? restQuery : {...restQuery, [RUN_ID_QUERY_PARAM]: runId},
    });
  }, [runId, location, navigate]);
}

/**
 * Consumes the resume query param in the current location after an out-of-band round-trip (e.g.
 * an OAuth reauth redirect). Once `ready` is true, it runs `onResume` and strips the marker.
 */
export function useSeerExplorerResumeDeepLink({
  onResume,
  ready,
}: {
  onResume: () => void;
  ready: boolean;
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const hasResumedRef = useRef(false);

  useEffect(() => {
    if (location.query?.[RESUME_RUN_QUERY_PARAM] !== '1') {
      hasResumedRef.current = false;
      return;
    }
    if (!ready || hasResumedRef.current) {
      return;
    }
    hasResumedRef.current = true;
    onResume();
    // oxlint-disable-next-line react/todo
    const {[RESUME_RUN_QUERY_PARAM]: _resume, ...restQuery} = location.query ?? {};
    navigate({...location, query: restQuery}, {replace: true});
  }, [location, navigate, ready, onResume]);
}

/**
 * Returns the URL of the current window with the run ID query param set.
 */
export function getExplorerUrl(runId: number | string): string {
  const url = new URL(window.location.href);
  url.searchParams.set(RUN_ID_QUERY_PARAM, String(runId));
  return url.toString();
}

/**
 * Returns the relative URL of the current window with the run ID query param set.
 * Pass `resume` to also mark the URL so the explorer continues the run once the
 * user returns from an out-of-band round-trip (e.g. OAuth reauth).
 */
export function getRelativeExplorerUrl(
  runId: number | string,
  {resume = false}: {resume?: boolean} = {}
): string {
  const url = new URL(window.location.href);
  url.searchParams.set(RUN_ID_QUERY_PARAM, String(runId));
  if (resume) {
    url.searchParams.set(RESUME_RUN_QUERY_PARAM, '1');
  }
  return url.pathname + url.search;
}

export function getExplorerFeedbackOptions(
  runId: SeerExplorerRunId | null
): UseFeedbackOptions {
  return {
    formTitle: 'Seer Agent Feedback',
    messagePlaceholder: 'How can we make Seer better for you?',
    tags: {
      'feedback.source': 'seer_explorer',
      'feedback.owner': 'ml-ai',
      ...(runId === null ? {} : {'seer.run_id': runId.toString()}),
      ...(runId === null ? {} : {explorer_url: getExplorerUrl(runId)}),
      ...(runId === null
        ? {}
        : {conversations_url: getConversationsUrlForExternalUse('sentry', runId)}),
    },
  };
}

/**
 * localStorage keys for Seer's persisted size in the sidebar split, one per dock
 * orientation (width when docked right, height when docked bottom). We persist
 * *Seer's* size — which is viewport-independent — rather than the content pane's,
 * so Seer keeps a fixed size and the content area flexes as the viewport changes.
 */
export const SEER_EXPLORER_SIDEBAR_SEER_SIZE_KEY = {
  right: 'seer-explorer-sidebar-seer-size:right',
  bottom: 'seer-explorer-sidebar-seer-size:bottom',
} as const;

/** Pixel step used when bucketing layout sizes for analytics cardinality. */
const SEER_EXPLORER_ANALYTICS_PIXEL_BUCKET = 50;

/**
 * Round a CSS-pixel layout size into coarse buckets for analytics (default 50px).
 * Keeps Amplitude distributions useful without exploding cardinality on exact
 * device widths/heights or drag endpoints.
 */
export function roundSeerExplorerAnalyticsPixels(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  return (
    Math.round(Math.max(0, value) / SEER_EXPLORER_ANALYTICS_PIXEL_BUCKET) *
    SEER_EXPLORER_ANALYTICS_PIXEL_BUCKET
  );
}

/** Current browser viewport size, bucketed for Seer Explorer analytics events. */
export function getSeerExplorerAnalyticsBrowserSize(): {
  browser_height: number;
  browser_width: number;
} {
  return {
    browser_width: roundSeerExplorerAnalyticsPixels(window.innerWidth),
    browser_height: roundSeerExplorerAnalyticsPixels(window.innerHeight),
  };
}

type SeerExplorerSidebarOrientation = 'right' | 'bottom';

/**
 * Resolves the dock preference to a concrete orientation. `auto` docks right
 * whenever the split container is wide enough to fit both panes side by side
 * (`fitsSideBySide`), and on short landscape viewports (e.g. phones in
 * landscape) where a bottom dock has no room; bottom otherwise.
 *
 * `fitsSideBySide` is measured on the container that wraps *both* the app and
 * Seer, not on the app pane (`#main`): the app pane shrinks when Seer docks
 * right, so gating on its width would flip the dock back and forth.
 */
export function useSeerExplorerSidebarOrientation(
  sidebarPosition: SeerExplorerSidebarPosition,
  fitsSideBySide: boolean
): SeerExplorerSidebarOrientation {
  const theme = useTheme();
  const isShortLandscape = useMedia(
    `(orientation: landscape) and (max-height: ${theme.breakpoints.xs})`
  );
  if (sidebarPosition === 'auto') {
    return fitsSideBySide || isShortLandscape ? 'right' : 'bottom';
  }
  return sidebarPosition;
}

/**
 * Every artifact in the conversation, from whichever channel carried it.
 *
 * A classic artifact tool appends to `block.artifacts`; Code Mode returns them on a tool result's
 * `structuredContent.artifacts`. Neither is converted into the other, so both are walked in run
 * order — blocks in sequence, and within a block its tool results in sequence
 * (codemode-structured-content-only).
 */
export function collectArtifacts(blocks: Block[]): Artifact[] {
  const artifacts: Artifact[] = [];
  for (const block of blocks) {
    artifacts.push(...(block.artifacts ?? []));
    for (const result of block.tool_results ?? []) {
      artifacts.push(...(result?.structuredContent?.artifacts ?? []));
    }
  }
  return artifacts;
}
