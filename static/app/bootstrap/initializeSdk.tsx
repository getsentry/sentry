import {useEffect} from 'react';
import {
  createRoutesFromChildren,
  matchRoutes,
  useLocation,
  useNavigationType,
} from 'react-router';
import {defineIntegration, isPlainObject, type Client, type Event} from '@sentry/core';
import * as Sentry from '@sentry/react';

import {NODE_ENV} from 'sentry/constants';
import {
  IGNORED_BREADCRUMB_FETCH_HOSTS,
  IGNORED_SPAN_NAMES,
  SENTRY_RELEASE_VERSION,
  SPA_DSN,
  SPA_MODE_ALLOW_URLS,
  SPA_MODE_TRACE_PROPAGATION_TARGETS,
} from 'sentry/constants/sdk';
import type {Config} from 'sentry/types/system';
import {addUIElementTagToSegmentSpan} from 'sentry/utils/performanceForSentry';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';

// Server-rendered templates use the SDK to report errors.
window.Sentry = Sentry;

let lastEventId: string | undefined;

export function getLastEventId(): string | undefined {
  return lastEventId;
}

// Each error type maps to the set of HTTP status codes it should be filtered for.
const FILTERED_STATUSES_BY_ERROR_TYPE: Readonly<Record<string, ReadonlySet<string>>> = {
  RequestError: new Set(['200', '400', '401', '402', '403', '404', '429']),
  BadRequestError: new Set(['400']),
  UnauthorizedError: new Set(['401']),
  ForbiddenError: new Set(['403']),
  NotFoundError: new Set(['404']),
  TooManyRequestsError: new Set(['429']),
};
const FILTERED_REQUEST_ERROR_VALUE_REGEX = /^(GET|POST|PUT|DELETE) .* (\d+)$/;
// A `RequestError` built without a response (the fetch itself failed, e.g. the
// page navigated away or the network dropped) has no status in its value
const NO_RESPONSE_REQUEST_ERROR_VALUE_REGEX = /^(GET|POST|PUT|PATCH|DELETE) \S+$/;

const ENDPOINT_TAG_REGEX = /^([A-Za-z]+ (\/[^/]+)+\/) \d+$/;

/**
 * Check if the message is from the console banner in `static/app/bootstrap/printConsoleBanner.ts`.
 */
function isConsoleBannerMessage(message: string | undefined): boolean {
  return !!message?.includes('Hey, you opened the console!');
}

// We check for `window.__initialData.user` property and only enable profiling
// for Sentry employees. This is to prevent a Violation error being visible in
// the browser console for our users.
const shouldOverrideBrowserProfiling = window?.__initialData?.user?.isSuperuser;

/**
 * Scope tags that carry over to a Sessions v2 session as attributes, under the
 * same names: the organization (`bootstrapRequests.tsx`), its plan (getsentry's
 * `registerSubscriptionScopeTags.tsx`) and the Sentry version.
 */
const SESSION_ATTRIBUTE_TAGS = [
  'organization',
  'organization.slug',
  'plan',
  'plan.name',
  'sentry_version',
  'customerDomain.subdomain',
] as const;

type ScopeTags = Record<string, unknown>;

/**
 * The attributes a Sessions v2 session of Sentry's own frontend carries, from
 * the scope tags errors are tagged with. The organization is the session's
 * account (`account.id`, read by the Accounts page), named by its slug (the
 * customer domain's subdomain until the organization loads), with its plan.
 */
export function getSessionAttributesFromTags(tags: ScopeTags): Record<string, string> {
  const attributes: Record<string, string> = {};
  for (const key of SESSION_ATTRIBUTE_TAGS) {
    const value = tags[key];
    if (typeof value === 'string' && value !== '' && value !== 'undefined') {
      attributes[key] = value;
    }
  }
  // On a customer domain the subdomain is the organization's slug, known from
  // the start rather than once the organization loads.
  const slug = attributes['organization.slug'] ?? attributes['customerDomain.subdomain'];
  if (slug) {
    attributes['account.id'] = slug;
    attributes['account.name'] = slug;
    if (attributes.plan) {
      attributes['account.plan'] = attributes.plan;
    }
  }
  return attributes;
}

function getScopeTags(): ScopeTags {
  return {
    ...Sentry.getGlobalScope().getScopeData().tags,
    ...Sentry.getIsolationScope().getScopeData().tags,
    ...Sentry.getCurrentScope().getScopeData().tags,
  };
}

/**
 * Copies the organization and plan tags onto each Sessions v2 session update as
 * it is sent. The organization loads after `Sentry.init`, so the first update
 * may have none; later updates carry it.
 */
const sessionAccountIntegration = defineIntegration(() => ({
  name: 'SentrySessionAccount',
  setup(client: Client) {
    client.on('beforeSendSession', session => {
      // Only Sessions v2 sessions have `attributes`.
      const target = session as {attributes?: Record<string, unknown>};
      if ('aggregates' in session || !target.attributes) {
        return;
      }
      Object.assign(target.attributes, getSessionAttributesFromTags(getScopeTags()));
    });
  },
}));

/**
 * One session per visit, kept across reloads until 30 minutes idle. The
 * `session` lifecycle is in the Sessions v2 SDK and not yet in its types.
 */
export const SESSIONS_V2_BROWSER_SESSION_OPTIONS = {lifecycle: 'session'} as const;

function getSessionsV2Integrations() {
  return [
    Sentry.browserSessionIntegration(
      SESSIONS_V2_BROWSER_SESSION_OPTIONS as unknown as Parameters<
        typeof Sentry.browserSessionIntegration
      >[0]
    ),
    sessionAccountIntegration(),
  ];
}

function getSentryIntegrations({sessionsV2}: {sessionsV2: boolean}) {
  const integrations = [
    Sentry.spanStreamingIntegration(),
    Sentry.extraErrorDataIntegration({
      // 6 is arbitrary, seems like a nice number
      depth: 6,
    }),
    Sentry.reactRouterBrowserTracingIntegration({
      useEffect,
      useLocation,
      useNavigationType,
      createRoutesFromChildren,
      matchRoutes,
      linkPreviousTrace: 'session-storage',
    }),
    ...(NODE_ENV === 'production' ? [Sentry.browserProfilingIntegration()] : []),
    Sentry.thirdPartyErrorFilterIntegration({
      filterKeys: ['sentry-spa'],
      behaviour: 'drop-error-if-contains-third-party-frames',
    }),
    Sentry.featureFlagsIntegration(),
    Sentry.userTimingIntegration(),
    Sentry.experimentalReportSdkConfigIntegration(),
    ...(sessionsV2 ? getSessionsV2Integrations() : []),
  ];

  return integrations;
}

/**
 * Initialize the Sentry SDK
 *
 * If `routes` is passed, we will instrument react-router. Not all
 * entrypoints require this.
 */
export function initializeSdk(config: Config) {
  // NOTE: This config is mutated by `commonInitialization`
  const {apmSampling, customerDomain, sentryConfig, userIdentity} = config;
  const tracesSampleRate = apmSampling ?? 0;
  const {sessionsV2: sessionsV2Option, ...sdkConfig} = sentryConfig;
  const sessionsV2 = sessionsV2Option === true;
  const extraTracePropagationTargets = SPA_DSN
    ? SPA_MODE_TRACE_PROPAGATION_TARGETS
    : [...sentryConfig.tracePropagationTargets];

  const sentryClient = Sentry.init({
    ...sdkConfig,
    ...(sessionsV2 && {_experiments: {sessionsV2: true}}),
    /**
     * For SPA mode, we need a way to overwrite the default DSN from backend
     * as well as `allowUrls`
     */
    dsn: SPA_DSN || sentryConfig?.dsn,
    /**
     * Frontend can be built with a `SENTRY_RELEASE_VERSION` environment
     * variable for release string, useful if frontend is deployed separately
     * from backend.
     */
    release: SENTRY_RELEASE_VERSION ?? sentryConfig?.release,
    allowUrls: SPA_DSN ? SPA_MODE_ALLOW_URLS : sentryConfig?.allowUrls,
    integrations: getSentryIntegrations({sessionsV2}),
    tracesSampleRate,
    profileSessionSampleRate: shouldOverrideBrowserProfiling ? 1 : 0.1,
    profileLifecycle: 'trace',
    tracePropagationTargets: ['localhost', /^\//, ...extraTracePropagationTargets],
    tracesSampler: context => {
      const op = context.attributes?.[Sentry.SEMANTIC_ATTRIBUTE_SENTRY_OP];
      if (typeof op === 'string' && op.startsWith('ui.action')) {
        return context.inheritOrSampleWith(tracesSampleRate / 100);
      }
      return context.inheritOrSampleWith(tracesSampleRate);
    },
    ignoreSpans: IGNORED_SPAN_NAMES,

    beforeSendSpan: span => {
      const op = span.attributes['sentry.op'];
      if (span.name && (op === 'pageload' || op === 'navigation')) {
        span.name = normalizeUrl(span.name, {forceCustomerDomain: true});
      }

      return span;
    },

    ignoreErrors: [
      /**
       * There is a bug in Safari, that causes `AbortError` when fetch is
       * aborted, and you are in the middle of reading the response. In Chrome
       * and other browsers, it is handled gracefully, where in Safari, it
       * produces additional error, that is jumping outside of the original
       * Promise chain and bubbles up to the `unhandledRejection` handler, that
       * we then captures as error.
       *
       * Ref: https://bugs.webkit.org/show_bug.cgi?id=215771
       */
      /AbortError: Fetch is aborted/i,
      /AbortError: The operation was aborted/i,
      /AbortError: signal is aborted without reason/i,
      /AbortError: The user aborted a request/i,
      /**
       * Ignore known browser failures while loading, installing, or starting
       * the service worker.
       */
      /service-worker\.js.*(?:failed|error|unsupported|bad HTTP|cannot|redirect)/i,
      /**
       * React internal error thrown when something outside react modifies the DOM
       * This is usually because of a browser extension or chrome translate page
       */
      "NotFoundError: Failed to execute 'removeChild' on 'Node': The node to be removed is not a child of this node.",
      "NotFoundError: Failed to execute 'insertBefore' on 'Node': The node before which the new node is to be inserted is not a child of this node.",
    ],

    beforeBreadcrumb(crumb) {
      const isFetch = crumb.category === 'fetch' || crumb.category === 'xhr';

      // Ignore fetch/xhr requests to certain hosts
      if (
        isFetch &&
        IGNORED_BREADCRUMB_FETCH_HOSTS.some(host => crumb.data?.url?.includes(host))
      ) {
        return null;
      }

      // Ignore the console banner
      if (crumb.category === 'console' && isConsoleBannerMessage(crumb.message)) {
        return null;
      }

      return crumb;
    },

    beforeSend(event, hint) {
      if (
        isFilteredRequestErrorEvent(event) ||
        isEventWithFileUrl(event) ||
        isWalletProviderError(hint.originalException)
      ) {
        return null;
      }

      handlePossibleUndefinedResponseBodyErrors(event);
      addEndpointTagToRequestError(event);
      if (sessionsV2) {
        addAccountTag(event);
      }
      lastEventId = event.event_id || hint.event_id;

      return event;
    },
  });

  // Track timeOrigin Selection by the SDK to see if it improves transaction durations
  Sentry.addEventProcessor((event: Sentry.Event, _hint?: Sentry.EventHint) => {
    event.tags = event.tags || {};
    return event;
  });

  if (userIdentity) {
    Sentry.setUser(userIdentity);
  }
  if (window.__SENTRY__VERSION) {
    Sentry.setTag('sentry_version', window.__SENTRY__VERSION);
    Sentry.setAttribute('sentry_version', window.__SENTRY__VERSION);
  }

  if (customerDomain) {
    Sentry.setTag('isCustomerDomain', 'yes');
    Sentry.setTag('customerDomain.organizationUrl', customerDomain.organizationUrl);
    Sentry.setTag('customerDomain.sentryUrl', customerDomain.sentryUrl);
    Sentry.setTag('customerDomain.subdomain', customerDomain.subdomain);
    Sentry.setAttributes({
      isCustomerDomain: 'yes',
      'customerDomain.organizationUrl': customerDomain.organizationUrl,
      'customerDomain.sentryUrl': customerDomain.sentryUrl,
      'customerDomain.subdomain': customerDomain.subdomain,
    });
  }

  if (sentryClient) {
    addUIElementTagToSegmentSpan(sentryClient);
  }
}

export function isFilteredRequestErrorEvent(event: Event): boolean {
  const exceptionValues = event.exception?.values;

  if (!exceptionValues) {
    return false;
  }

  // In case there's a chain, we take the last entry, because that's the one
  // passed to `captureException`, and the one right before that, since
  // `RequestError`s are used as the main error's `cause` value in
  // `handleXhrErrorResponse`
  const mainAndMaybeCauseErrors = exceptionValues.slice(-2);

  for (const error of mainAndMaybeCauseErrors) {
    const {type = '', value = ''} = error;

    if (type === 'RequestError' && NO_RESPONSE_REQUEST_ERROR_VALUE_REGEX.test(value)) {
      return true;
    }

    const allowedStatuses = FILTERED_STATUSES_BY_ERROR_TYPE[type];
    if (allowedStatuses) {
      const match = FILTERED_REQUEST_ERROR_VALUE_REGEX.exec(value);
      if (match && allowedStatuses.has(match[2]!)) {
        return true;
      }
    }
  }

  return false;
}

export function isEventWithFileUrl(event: Event): boolean {
  return !!event.request?.url?.startsWith('file://');
}

/**
 * Crypto wallet browser extensions inject an EIP-1193 provider into every page
 * and reject with plain `{code, message}` objects (e.g. 4001 user rejected,
 * 4900 disconnected, -32603 internal JSON-RPC error). They carry no stack
 * trace, so `thirdPartyErrorFilterIntegration` can't attribute them to the
 * extension, and they surface as "Object captured as promise rejection with
 * keys: code, message".
 *
 * Ref: https://eips.ethereum.org/EIPS/eip-1193#provider-errors
 */
export function isWalletProviderError(originalException: unknown): boolean {
  if (!isPlainObject(originalException)) {
    return false;
  }

  const {code, message} = originalException;
  if (typeof code !== 'number' || typeof message !== 'string') {
    return false;
  }

  const isProviderErrorCode = code >= 4000 && code <= 4999;
  // JSON-RPC 2.0 reserves -32768 to -32000 for pre-defined errors
  const isJsonRpcErrorCode = code >= -32768 && code <= -32000;
  return isProviderErrorCode || isJsonRpcErrorCode;
}

/** Tag and set fingerprint for UndefinedResponseBodyError events */
function handlePossibleUndefinedResponseBodyErrors(event: Event): void {
  // One or both of these may be undefined, depending on the type of event
  const [mainError, causeError] = event.exception?.values?.slice(-2).reverse() || [];

  const mainErrorIsURBE = mainError?.type === 'UndefinedResponseBodyError';
  const causeErrorIsURBE = causeError?.type === 'UndefinedResponseBodyError';

  if (mainErrorIsURBE || causeErrorIsURBE) {
    mainError!.type = 'UndefinedResponseBodyError';
    event.tags = {...event.tags, undefinedResponseBody: true};
    event.fingerprint = mainErrorIsURBE
      ? ['UndefinedResponseBodyError as main error']
      : ['UndefinedResponseBodyError as cause error'];
  }
}

/**
 * Tags an error with the session's account (`account.id`, the organization
 * slug), so the Accounts page counts each organization's errors and issues.
 */
export function addAccountTag(event: Event): void {
  const slug = event.tags?.['organization.slug'];
  if (typeof slug === 'string' && slug && event.tags?.['account.id'] === undefined) {
    event.tags = {...event.tags, 'account.id': slug};
  }
}

export function addEndpointTagToRequestError(event: Event): void {
  const errorMessage = event.exception?.values?.[0]!.value || '';

  // The capturing group here turns `GET /dogs/are/great 500` into just `GET /dogs/are/great`
  const messageMatch = ENDPOINT_TAG_REGEX.exec(errorMessage);

  if (messageMatch) {
    event.tags = {...event.tags, endpoint: messageMatch[1]};
  }
}
