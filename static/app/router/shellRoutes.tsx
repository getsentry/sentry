import {Outlet, useRouteError, type RouteObject} from 'react-router';

import {InitialLoadingIndicator} from 'sentry/components/initialLoadingIndicator';
import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import {ScrapsProviders} from 'sentry/scrapsProviders';
import {errorHandler} from 'sentry/utils/errorHandler';
import {ProvideAriaRouter} from 'sentry/utils/provideAriaRouter';
import {App} from 'sentry/views/app';
import {AppBodyContentRoute} from 'sentry/views/app/appBodyContent';
import {AuthenticatedApiErrorHandler} from 'sentry/views/app/authenticatedApiErrorHandler';
import {OrganizationLayout} from 'sentry/views/organizationLayout';
import {RouteError} from 'sentry/views/routeError';
import {RouteNotFound} from 'sentry/views/routeNotFound';

import {routeHook} from './routeHook';
import {
  ROUTE_SECTION_NAMES,
  ROUTE_SECTIONS,
  routeSlotId,
  type RouteSlot,
} from './routeSectionManifest';
import {NOT_FOUND_ROUTE_ID} from './routeSections';
import {translateSentryRoute} from './translateSentryRoute';
import type {SentryRouteObject} from './types';

function AppRoot() {
  return (
    <ProvideAriaRouter>
      <ScrapsProviders>
        <Outlet />
      </ScrapsProviders>
    </ProvideAriaRouter>
  );
}

/**
 * Rendered when a route section fails to load, and for render errors that no
 * route level error boundary caught.
 */
function ShellRouteError() {
  const error = useRouteError();
  return <RouteError error={error instanceof Error ? error : new Error(String(error))} />;
}

/**
 * Empty routes that mark where each route section is mounted. Giving every
 * section its own position keeps route ranking independent of the order
 * sections are loaded in.
 */
function sectionSlots(slot: RouteSlot): SentryRouteObject[] {
  return ROUTE_SECTION_NAMES.filter(name =>
    (ROUTE_SECTIONS[name].slots as readonly RouteSlot[]).includes(slot)
  ).map(name => ({id: routeSlotId(name, slot), children: []}));
}

/**
 * Builds the routes the app boots with: the layouts every page renders in, the
 * routes provided by hooks, and the in-layout "Page Not Found" route.
 *
 * Every other route lives in a route section (see ./routeSectionManifest) that
 * is mounted into its slot on navigation. ./routes has the complete table.
 *
 * - `public`, `root`: under `AppBodyContentRoute`, outside of an organization.
 * - `org`: under `OrganizationLayout`, which renders the navigation and loads
 *   the organization into context. Top level routes need `withOrgPath` to
 *   support installs that are not using customer domains.
 */
export function buildShellRoutes(): RouteObject[] {
  const appRoutes: SentryRouteObject = {
    component: AppRoot,
    children: [
      {
        path: '/',
        component: errorHandler(App),
        children: [
          {
            component: errorHandler(AppBodyContentRoute),
            children: sectionSlots('public'),
          },
          ...sectionSlots('auth'),
          {
            component: AuthenticatedApiErrorHandler,
            children: [
              {
                component: errorHandler(AppBodyContentRoute),
                children: [
                  {index: true, component: make(() => import('sentry/views/app/root'))},
                  routeHook('routes:root'),
                  ...sectionSlots('root'),
                ],
              },
              {
                component: errorHandler(OrganizationLayout),
                children: [
                  ...sectionSlots('org'),
                  {
                    id: NOT_FOUND_ROUTE_ID,
                    path: '*',
                    component: errorHandler(RouteNotFound),
                  },
                ],
              },
              ...sectionSlots('app'),
            ],
          },
        ],
      },
    ],
  };

  return [
    {
      ...translateSentryRoute(appRoutes),
      // Keeps the server rendered loader on screen while the route section for
      // the initial URL is fetched.
      hydrateFallbackElement: <InitialLoadingIndicator />,
      errorElement: <ShellRouteError />,
    },
  ];
}
