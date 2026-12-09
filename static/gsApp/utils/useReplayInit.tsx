import {useEffect, useState} from 'react';
import type {BrowserClientReplayOptions} from '@sentry/core/browser';
import type {replayIntegration} from '@sentry/react';
import {getClient} from '@sentry/react';

import {onFirstInteraction} from 'sentry/bootstrap/onFirstInteraction';
import {isStaticString} from 'sentry/locale';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';
import {useUser} from 'sentry/utils/useUser';

import {runWhenIdle} from 'getsentry/utils/runWhenIdle';

type ReplayIntegration = ReturnType<typeof replayIntegration>;

/**
 * Same as `Sentry.getReplay()`, without statically importing the replay SDK.
 */
export function getSdkReplay(): ReplayIntegration | undefined {
  return getClient()?.getIntegrationByName<ReplayIntegration>('Replay');
}

/**
 * Masking function for rrweb text nodes.
 *
 * rrweb may pass non-string values at runtime despite the TypeScript type
 * signature. Guard against this so `isStaticString` (which calls `.trim()`)
 * never receives a non-string and throws a TypeError.
 */
export function replayMaskFn(text: unknown): string {
  if (typeof text !== 'string') {
    return '';
  }
  return isStaticString(text) ? text : text.replace(/\S/g, '*');
}

// Single replayRef across the whole app, even if this hook is called multiple times
let replayRef: ReplayIntegration | null = null;
// Subscribers waiting for replayRef to become non-null. Needed because
// useReplayReady can be mounted around the same async init that
// useReplayInit drives: the initiator's `setReady` only updates its own
// component, so other subscribers have to be notified explicitly.
const readyListeners = new Set<() => void>();

// The replay SDK is not fetched until the page is interacted with, an error is
// captured, or something asks for a replay. Set while useReplayInit waits.
let startPendingReplay: (() => void) | null = null;
let replayRequested = false;

/**
 * Loads the replay SDK now instead of on the first interaction. For flows that
 * must be recorded from the start.
 */
export function requestReplay(): void {
  replayRequested = true;
  startPendingReplay?.();
}

/**
 * Whether the replay SDK is in the middle of a session replay for this tab,
 * which a page load has to pick up again right away.
 */
function hasOngoingSessionReplay(): boolean {
  try {
    const session = JSON.parse(
      sessionStorageWrapper.getItem('sentryReplaySession') ?? ''
    );
    return session?.sampled === 'session';
  } catch {
    return false;
  }
}

/**
 * Subscribe to whether the Sentry Replay integration has been registered.
 *
 * Use this when a component needs to wait for `getSdkReplay()` to
 * return non-null (e.g. before flushing for a forced replay) but should
 * NOT drive registration itself. Registration happens at the App root
 * via `useReplayInit` mounted in the `component:replay-init` hook.
 */
export function useReplayReady(): boolean {
  // replayRef is assigned synchronously and there is no `await` between the
  // assignment and `client.addIntegration(replayRef)` (see useReplayInit),
  // so a non-null replayRef observed from any render means the integration
  // is registered and `getSdkReplay()` will return it.
  const [ready, setReady] = useState(() => replayRef !== null);

  useEffect(() => {
    if (replayRef) {
      // Integration was registered before this subscriber mounted; flip now.
      // oxlint-disable-next-line react/set-state-in-effect
      setReady(true);
      return;
    }
    // No integration yet. Subscribe so we get notified when init finishes.
    const listener = () => setReady(true);
    readyListeners.add(listener);
    return () => {
      readyListeners.delete(listener);
    };
  }, []);

  return ready;
}

/**
 * Load the Sentry Replay integration based on the feature flag.
 *
 * Mounted at the App root via the `component:replay-init` hook so
 * registration covers every route — including non-org routes like
 * `/onboarding/*`. Consumers that need to know when registration has
 * completed should call `useReplayReady`.
 */
export function useReplayInit(): boolean {
  const user = useUser();
  const ready = useReplayReady();

  useEffect(() => {
    async function init(sessionSampleRate: number, errorSampleRate: number) {
      // oxlint-disable-next-line react/todo
      const {replayIntegration} = await import('getsentry/utils/replayIntegration');

      if (!replayRef) {
        const client = getClient();

        if (!client) {
          return;
        }

        const options = client.getOptions() as BrowserClientReplayOptions;
        options.replaysSessionSampleRate = sessionSampleRate;
        options.replaysOnErrorSampleRate = errorSampleRate;

        replayRef = replayIntegration({
          maskAllText: true,
          _experiments: {captureExceptions: true, traceInternals: true},
          // These are substring matchers for request URLs, not URLs to request.
          /* eslint-disable @sentry/no-relative-api-url */
          networkDetailAllowUrls: ['/api/0/'],
          networkDetailDenyUrls: [
            '/api/0/customers/',
            '/api/0/invoices/',
            /* eslint-enable @sentry/no-relative-api-url */
            /\/api\/0\/projects\/[^/]*\/[^/]*\/replays\/[^/]*\/recording-segments\//,
          ],
          networkRequestHeaders: ['sentry-trace', 'origin'],
          networkResponseHeaders: [
            'access-control-allow-headers',
            'access-control-allow-methods',
            'access-control-allow-origin',
            'access-control-expose-headers',
            'allow',
            'link',
            'x-sentry-rate-limit-concurrentlimit',
            'x-sentry-rate-limit-concurrentremaining',
            'x-sentry-rate-limit-limit',
            'x-sentry-rate-limit-remaining',
            'x-sentry-rate-limit-reset',
            'x-served-by',
          ],
          maskFn: replayMaskFn,

          slowClickIgnoreSelectors: [
            '[aria-label*="download" i]',
            '[aria-label*="export" i]',
          ],
        });

        client.addIntegration(replayRef);
        // Notify any useReplayReady subscribers that the integration is ready.
        readyListeners.forEach(l => l());
      }
    }

    if (process.env.NODE_ENV !== 'production' || process.env.IS_ACCEPTANCE_TEST) {
      return;
    }

    if (!user) {
      return;
    }

    const sessionSampleRate = user.isStaff ? 1 : 0.05;
    const errorSampleRate = 1;

    // NOTE: if this component is unmounted (e.g. when org is switched), we will continue to record!
    // This can be changed by calling `stop/start()` on unmount/mount respectively.
    const start = () => init(sessionSampleRate, errorSampleRate);

    if (replayRequested || hasOngoingSessionReplay()) {
      return runWhenIdle(start, 10_000);
    }

    // A page nobody interacts with has nothing worth replaying, so it does not
    // fetch the replay SDK. Errors captured before the first interaction are
    // not covered by a replay, the ones after it are.
    const controller = new AbortController();
    const startOnce = () => {
      if (controller.signal.aborted) {
        return;
      }
      controller.abort();
      start();
    };
    const cancelInteraction = onFirstInteraction(startOnce);
    const removeErrorListener = getClient()?.on('beforeSendEvent', event => {
      if (event.type === undefined) {
        startOnce();
      }
    });
    startPendingReplay = startOnce;
    controller.signal.addEventListener('abort', () => {
      cancelInteraction();
      removeErrorListener?.();
      startPendingReplay = null;
    });

    return () => controller.abort();
  }, [user]);

  return ready;
}
