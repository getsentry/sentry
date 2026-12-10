import {useCallback, useSyncExternalStore} from 'react';
import * as Sentry from '@sentry/react';

import {
  useLLMContext,
  useLLMContextPageScope,
  useLLMContextRegistry,
} from 'sentry/views/seerExplorer/contexts/llmContext';
import type {
  LLMContextNodeType,
  LLMContextSnapshot,
} from 'sentry/views/seerExplorer/contexts/llmContextTypes';

import {useAsciiSnapshot} from './useAsciiSnapshot';

/** Structured routes and the nodes that can publish their page context. */
const PAGE_CONTEXT_READY_NODES = new Map<string, readonly LLMContextNodeType[]>([
  // Dashboards with widgets wait for a widget. Onboarding publishes the dashboard.
  ['/dashboard/:dashboardId/', ['dashboard', 'widget']],
  ['/dashboard/:dashboardId/widget-builder/widget/new/', ['widget-builder']],
  [
    '/dashboard/:dashboardId/widget-builder/widget/:widgetIndex/edit/',
    ['widget-builder'],
  ],
  ['/explore/logs/', ['logs-explorer']],
  ['/explore/logs/trace/:traceSlug/', ['trace']],
  ['/explore/metrics/', ['metrics-explorer']],
  ['/explore/profiling/', ['profiling-explorer']],
  ['/explore/releases/', ['releases-list']],
  ['/explore/replays/', ['replays-list']],
  ['/explore/replays/:replaySlug/', ['replay-detail']],
  ['/explore/traces/', ['traces-explorer']],
  ['/explore/traces/trace/:traceSlug/', ['trace']],
  ['/issues/', ['issue-list']],
  ['/issues/views/:viewId/', ['issue-list']],
  ['/issues/errors-outages/', ['issue-list']],
  ['/issues/breached-metrics/', ['issue-list']],
  ['/issues/warnings/', ['issue-list']],
  ['/issues/:groupId/', ['issue-detail']],
  ['/issues/:groupId/events/', ['issue-detail']],
  ['/issues/:groupId/events/:eventId/', ['issue-detail']],
  ['/issues/:groupId/replays/', ['issue-detail']],
  ['/issues/:groupId/attachments/', ['issue-detail']],
  ['/monitors/', ['monitor-list']],
  ['/monitors/:detectorId/', ['monitor-detail']],
  ['/monitors/:detectorId/edit/', ['monitor-builder']],
  ['/monitors/alerts/', ['alert-list']],
  ['/monitors/alerts/:automationId/', ['alert-detail']],
  ['/monitors/alerts/:automationId/edit/', ['alert-builder']],
  ['/monitors/crons/', ['monitor-list']],
  ['/monitors/errors/', ['monitor-list']],
  ['/monitors/metrics/', ['monitor-list']],
  ['/monitors/mobile-builds/', ['monitor-list']],
  ['/monitors/my-monitors/', ['monitor-list']],
  ['/monitors/uptime/', ['monitor-list']],
  ['/seer/investigations/:investigationId/', ['investigation']],
]);

/**
 * Whether the route sends the structured snapshot as page context. Only that
 * snapshot carries a table selection; other routes send an ASCII rendering.
 */
export function hasStructuredPageContext(route: string): boolean {
  return PAGE_CONTEXT_READY_NODES.has(route);
}

type CapturedPageContext = {
  /** Whether `screenshot` is the structured snapshot rather than an ASCII rendering. */
  isStructured: boolean;
  screenshot: string | undefined;
  snapshot: LLMContextSnapshot | undefined;
};

/**
 * Captures what the user is looking at, as sent to Seer with chat messages and
 * suggestion requests. Call from effects or event handlers, not during render.
 */
export function usePageContextCapture() {
  const captureAsciiSnapshot = useAsciiSnapshot();
  const {getLLMContext} = useLLMContext();

  return useCallback(
    ({
      route,
      allowStructured,
      publishedSnapshot,
    }: {
      allowStructured: boolean;
      route: string;
      publishedSnapshot?: LLMContextSnapshot;
    }): CapturedPageContext => {
      // The snapshot is the source of location for both branches below, so take it
      // once here rather than only on the structured path.
      let snapshot: LLMContextSnapshot | undefined;
      try {
        snapshot = publishedSnapshot ?? getLLMContext();
      } catch (e) {
        Sentry.captureException(e);
      }

      // Send structured LLMContext JSON on allowlisted pages; fall back to a
      // coarse ASCII screenshot everywhere else.
      if (snapshot && allowStructured && hasStructuredPageContext(route)) {
        try {
          return {snapshot, screenshot: JSON.stringify(snapshot), isStructured: true};
        } catch (e) {
          Sentry.captureException(e);
        }
      }
      return {
        snapshot,
        screenshot: captureAsciiSnapshot?.(snapshot?.location),
        isStructured: false,
      };
    },
    [captureAsciiSnapshot, getLLMContext]
  );
}

export function usePublishedPageContext(route: string) {
  const {
    subscribe,
    getPageSnapshot,
    isPageReady: checkPageReady,
  } = useLLMContextRegistry();
  const scope = useLLMContextPageScope();
  const requiredNodeTypes = PAGE_CONTEXT_READY_NODES.get(route);
  const isPageReady = useSyncExternalStore(subscribe, () =>
    checkPageReady(scope, requiredNodeTypes)
  );
  const readSnapshot = useCallback(
    () => getPageSnapshot(scope, requiredNodeTypes),
    [getPageSnapshot, scope, requiredNodeTypes]
  );

  return {isPageReady, readSnapshot};
}
