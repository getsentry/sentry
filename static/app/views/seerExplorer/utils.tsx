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

import type {
  Artifact,
  Block,
  SeerExplorerRunId,
  SeerExplorerResponse,
  SeerExplorerSidebarPosition,
} from './types';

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

export function parseRunIdParam(value: string): SeerExplorerRunId | null {
  if (/^\d+$/.test(value)) {
    return Number(value);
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
