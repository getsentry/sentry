import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';

import {ProjectEventRedirect} from './shared';

export function makeProjectsChildren(): SentryRouteObject[] {
  const projectsChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/projectsDashboard'))},
    {
      path: 'new/',
      component: make(() => import('sentry/views/projectInstall/newProjectLayout')),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/projectInstall/newProject')),
        },
      ],
    },
    {path: ':projectId/', component: make(() => import('sentry/views/projectDetail'))},
    {path: ':projectId/events/:eventId/', component: ProjectEventRedirect},
    {
      path: ':projectId/getting-started/',
      component: make(() => import('sentry/views/projectInstall/gettingStarted')),
    },
  ];

  return projectsChildren;
}

export function routes(): SectionRoutes {
  const projectsChildren = makeProjectsChildren();
  const projectsRoutes: SentryRouteObject = {
    path: '/projects/',
    component: make(() => import('sentry/views/projects/')),
    withOrgPath: true,
    children: projectsChildren,
  };

  return {org: [projectsRoutes]};
}
