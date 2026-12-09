import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';

export function routes(): SectionRoutes {
  const seerChildren: SentryRouteObject[] = [
    {index: true, redirectTo: 'automations/'},
    {
      path: 'investigations/',
      component: make(() => import('sentry/views/investigations')),
    },
    {
      path: 'investigations/:investigationId/',
      component: make(() => import('sentry/views/investigations/detail')),
    },
    {
      path: 'automations/',
      component: make(() => import('sentry/views/seerWorkflows')),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/seerWorkflows/automations')),
        },
        {
          path: 'runs/',
          component: make(() => import('sentry/views/seerWorkflows/automations/runs')),
        },
      ],
    },
    {
      path: 'automations/new/',
      component: make(() => import('sentry/views/seerWorkflows/automations/new')),
    },
    {
      path: 'automations/:automationId/',
      component: make(() => import('sentry/views/seerWorkflows/automations/detail')),
      children: [
        {
          index: true,
          component: make(
            () => import('sentry/views/seerWorkflows/automations/detail/configuration')
          ),
        },
        {
          path: 'runs/',
          component: make(
            () => import('sentry/views/seerWorkflows/automations/detail/runs')
          ),
        },
      ],
    },
    {
      path: 'classifiers/',
      component: make(() => import('sentry/views/classifiers')),
      children: [
        {index: true, component: make(() => import('sentry/views/classifiers/list'))},
        {path: 'new/', component: make(() => import('sentry/views/classifiers/new'))},
        {
          path: ':classifierId/',
          component: make(() => import('sentry/views/classifiers/detail')),
        },
      ],
    },
  ];
  const seerRoutes: SentryRouteObject = {
    path: '/seer/',
    withOrgPath: true,
    children: seerChildren,
  };

  return {org: [seerRoutes]};
}
