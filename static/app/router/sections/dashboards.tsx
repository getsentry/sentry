import {Outlet} from 'react-router';

import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';

import {makeTraceView} from './shared';

function NoOp() {
  return <Outlet />;
}

export function routes(): SectionRoutes {
  const traceView = makeTraceView();
  const dashboardChildren: SentryRouteObject[] = [
    {
      path: '/dashboards/',
      component: withDomainRequired(NoOp),
      customerDomainOnlyRoute: true,
      children: [
        {index: true, component: make(() => import('sentry/views/dashboards/manage'))},
        traceView,
      ],
    },
    {
      path: '/organizations/:orgId/dashboards/',
      component: withDomainRedirect(NoOp),
      children: [
        {index: true, component: make(() => import('sentry/views/dashboards/manage'))},
        traceView,
      ],
    },
    {
      path: '/dashboards/new/from-seer/',
      component: make(() => import('sentry/views/dashboards/createFromSeer')),
      withOrgPath: true,
    },
    {
      path: '/dashboards/new/',
      component: make(() => import('sentry/views/dashboards/create')),
      withOrgPath: true,
      children: [
        // new widget builder routes
        {
          path: 'widget-builder/widget/:widgetIndex/edit/',
          component: make(() => import('sentry/views/dashboards/create')),
        },
        {
          path: 'widget-builder/widget/new/',
          component: make(() => import('sentry/views/dashboards/create')),
        },
      ],
    },
    {
      path: '/organizations/:orgId/dashboards/:dashboardId/',
      redirectTo: '/organizations/:orgId/dashboard/:dashboardId/',
    },
    {
      path: '/dashboards/:dashboardId/',
      redirectTo: '/dashboard/:dashboardId/',
      customerDomainOnlyRoute: true,
    },
    {
      path: '/dashboard/:dashboardId/',
      component: make(() => import('sentry/views/dashboards/view')),
      withOrgPath: true,
      children: [
        {
          path: 'widget-builder/widget/:widgetIndex/edit/',
          component: make(() => import('sentry/views/dashboards/view')),
        },
        {
          path: 'widget-builder/widget/new/',
          component: make(() => import('sentry/views/dashboards/view')),
        },
        {
          path: 'widget/:widgetId/',
          component: make(() => import('sentry/views/dashboards/view')),
        },
      ],
    },
  ];
  const dashboardRoutes: SentryRouteObject = {
    component: make(() => import('sentry/views/dashboards/dashboardsContainer')),
    children: dashboardChildren,
  };

  return {org: [dashboardRoutes]};
}
