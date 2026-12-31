import {isValidElement} from 'react';
import {matchRoutes, type RouteObject} from 'react-router';

import {USING_CUSTOMER_DOMAIN} from 'sentry/constants';

import {Redirect} from './translateSentryRoute';

/**
 * Markdown re-renders links on every streamed chunk and the route tree is large,
 * so cache match results per route config.
 */
const routeMatchCache = new WeakMap<RouteObject[], Map<string, boolean>>();

const PARAM_ONLY_PATH = /^:\w+\/?$/;

export function isRedirectRoute(route: RouteObject): boolean {
  return isValidElement(route.element) && route.element.type === Redirect;
}

/**
 * Whether `path` resolves to a real frontend route. Three kinds of match don't
 * count: one ending on a bare `*` splat (the app's 404 handlers), one whose
 * pattern starts with a param (the legacy `/:orgId/` and `/:orgId/:projectId/`
 * redirects, which accept any one- or two-segment path), and one ending on a
 * param-only redirect or layout (e.g. `/settings/:orgId/:projectId/`), which
 * also accepts any segment, including a mistyped page name. On customer
 * domains, a match that fills the stripped `:orgId` doesn't count either.
 */
export function matchesKnownRoute(routeConfig: RouteObject[], path: string): boolean {
  let cache = routeMatchCache.get(routeConfig);
  if (!cache) {
    cache = new Map();
    routeMatchCache.set(routeConfig, cache);
  }
  const cached = cache.get(path);
  if (cached !== undefined) {
    return cached;
  }
  let isKnown = false;
  try {
    const matches = matchRoutes(routeConfig, path);
    const leafRoute = matches?.at(-1)?.route;
    const firstSegment = matches
      ?.map(match => match.route.path ?? '')
      .join('/')
      .split('/')
      .find(Boolean);
    const isParamCatchAll =
      leafRoute !== undefined &&
      PARAM_ONLY_PATH.test(leafRoute.path ?? '') &&
      (isRedirectRoute(leafRoute) || !!leafRoute.children?.length);
    // Customer-domain paths have the org slug stripped, so a match that still
    // fills `:orgId` took some other segment as the slug (e.g. `/settings/typo/`).
    const fillsStrippedOrgId =
      USING_CUSTOMER_DOMAIN && matches?.at(-1)?.params.orgId !== undefined;
    isKnown =
      leafRoute !== undefined &&
      leafRoute.path !== '*' &&
      !firstSegment?.startsWith(':') &&
      !isParamCatchAll &&
      !fillsStrippedOrgId;
  } catch {
    isKnown = false;
  }
  cache.set(path, isKnown);
  return isKnown;
}
