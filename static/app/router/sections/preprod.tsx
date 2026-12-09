import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {errorHandler} from 'sentry/utils/errorHandler';
import {RouteNotFound} from 'sentry/views/routeNotFound';

export function routes(): SectionRoutes {
  const preprodChildren: SentryRouteObject[] = [
    {
      path: 'size/:artifactId/',
      component: make(() => import('sentry/views/preprod/buildDetails/buildDetails')),
    },
    {
      path: 'install/:artifactId/',
      component: make(() => import('sentry/views/preprod/install/installPage')),
    },
    {
      path: 'size/compare/',
      children: [
        {index: true, component: errorHandler(RouteNotFound)},
        {
          path: ':headArtifactId/',
          component: make(
            () => import('sentry/views/preprod/buildComparison/buildComparison')
          ),
        },
        {
          path: ':headArtifactId/:baseArtifactId/',
          component: make(
            () => import('sentry/views/preprod/buildComparison/buildComparison')
          ),
        },
      ],
    },
    {
      path: 'snapshots/:snapshotId/',
      component: make(() => import('sentry/views/preprod/snapshots/snapshots')),
    },
    {
      path: 'snapshots/latest-base/:projectId/:appId/',
      component: make(
        () => import('sentry/views/preprod/snapshots/latestBaseSnapshotResolver')
      ),
    },
    // TODO(EME-735): Remove old routes after backend deployment
    {
      path: ':projectId/:artifactId/',
      component: make(() => import('sentry/views/preprod/redirects/legacyUrlRedirect')),
    },
    {
      path: ':projectId/:artifactId/install/',
      component: make(() => import('sentry/views/preprod/redirects/legacyUrlRedirect')),
    },
    {
      path: ':projectId/compare/:headArtifactId/',
      component: make(() => import('sentry/views/preprod/redirects/legacyUrlRedirect')),
    },
    {
      path: ':projectId/compare/:headArtifactId/:baseArtifactId/',
      component: make(() => import('sentry/views/preprod/redirects/legacyUrlRedirect')),
    },
  ];
  const preprodRoutes: SentryRouteObject = {
    path: '/preprod/',
    component: make(() => import('sentry/views/preprod/index')),
    withOrgPath: true,
    children: preprodChildren,
  };

  return {org: [preprodRoutes]};
}
