import {useEffect} from 'react';
import {Navigate, useMatches, type NavigateProps, type RouteObject} from 'react-router';
import * as Sentry from '@sentry/react';

import {USING_CUSTOMER_DOMAIN} from 'sentry/constants';
import {getRoutePattern} from 'sentry/utils/getRouteStringFromRoutes';
import {replaceRouterParams} from 'sentry/utils/replaceRouterParams';
import {useParams} from 'sentry/utils/useParams';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';

import {PRELOAD_HANDLE} from './preloadHandle';
import type {SentryRouteObject} from './types';

interface RedirectProps extends Omit<NavigateProps, 'to'> {
  /**
   * Our Redirect only supports string to
   */
  to: string;
}

/**
 * Wraps a declarative `Navigate` component to interpolate the params of `to`
 */
export function Redirect({to, ...rest}: RedirectProps) {
  const params = useParams();
  const matches = useMatches();

  useEffect(() => {
    const routePath = matches.map(getRoutePattern).filter(Boolean).join('/');

    Sentry.startSpan(
      {name: 'Redirect route used', op: 'navigation.redirect', attributes: {routePath}},
      () => {
        // End span automatically
      }
    );
  }, [matches]);

  return <Navigate to={replaceRouterParams(to, params)} {...rest} />;
}
Redirect.displayName = 'Redirect';

function getElement(Component: React.ComponentType<any> | undefined) {
  return Component ? <Component /> : undefined;
}

/**
 * Sentry route objects carry app policies such as domain routing, breadcrumbs,
 * and preloading. Translating this schema remains necessary across router
 * runtime upgrades.
 */
export function translateSentryRoute(tree: SentryRouteObject): RouteObject {
  const {name, path, withOrgPath, redirectTo, customerDomainOnlyRoute, component} = tree;

  if (customerDomainOnlyRoute && !USING_CUSTOMER_DOMAIN) {
    return {};
  }

  if (redirectTo !== undefined) {
    return {
      index: tree.index,
      path,
      element: <Redirect to={redirectTo} replace />,
      handle: {...tree.handle, registeredPath: path},
    };
  }

  // Analytics, referrers, issue tabs, and redirect spans use the unresolved path
  // from the match handle.
  const handle: Record<string, unknown> = {...tree.handle, name, path};

  if (component && PRELOAD_HANDLE in component) {
    handle[PRELOAD_HANDLE] = component[PRELOAD_HANDLE];
  }

  if (tree.index) {
    return {index: true, element: getElement(component), handle};
  }

  const children = tree.children?.map(translateSentryRoute);

  // Witohut the withOrgPath we only need to generate a single route, otherwise
  // we need to generate multiple routes, one including the
  // /organizations/:ogId prefix, and one without
  if (!withOrgPath) {
    return {id: tree.id, path, element: getElement(component), handle, children};
  }

  const dualRoutes: RouteObject[] = [];

  const hasComponent = !!component;

  if (USING_CUSTOMER_DOMAIN) {
    dualRoutes.push({
      path,
      element: hasComponent ? getElement(withDomainRequired(component)) : undefined,
      handle,
      children,
    });
  }

  const orgPath = `/organizations/:orgId${path}`;
  dualRoutes.push({
    path: orgPath,
    element: hasComponent ? getElement(withDomainRedirect(component)) : undefined,
    // Both variants share handle.path for analytics. Redirects need the registered path.
    handle: {...handle, registeredPath: orgPath},
    children,
  });

  return {children: dualRoutes};
}
