import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import {routeHook} from 'sentry/router/routeHook';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {OrganizationStatsWrapper} from 'sentry/views/organizationStats/organizationStatsWrapper';

export function makeStatsChildren(): SentryRouteObject[] {
  const statsChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/organizationStats'))},
    routeHook('routes:stats'),
    {
      component: make(() => import('sentry/views/organizationStats/teamInsights')),
      children: [
        {
          path: 'issues/',
          component: make(
            () => import('sentry/views/organizationStats/teamInsights/issues')
          ),
        },
        {
          path: 'health/',
          component: make(
            () => import('sentry/views/organizationStats/teamInsights/health')
          ),
        },
      ],
    },
  ];

  return statsChildren;
}

export function routes(): SectionRoutes {
  const statsChildren = makeStatsChildren();
  const statsRoutes: SentryRouteObject = {
    children: [
      {
        path: '/stats/',
        withOrgPath: true,
        component: OrganizationStatsWrapper,
        children: statsChildren,
      },
      {
        path: '/organizations/:orgId/stats/team/',
        redirectTo: '/organizations/:orgId/stats/issues/',
      },
    ],
  };

  return {org: [statsRoutes]};
}
