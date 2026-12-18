import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SentryRouteObject} from 'sentry/router/types';
import {SEER_AUTO_OPEN_HANDLE} from 'sentry/views/seerExplorer/autoOpen';

export const automationRoutes: SentryRouteObject = {
  path: 'alerts/',
  children: [
    {
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/automations/list')),
          handle: SEER_AUTO_OPEN_HANDLE,
        },
      ],
    },
    {
      path: 'new',
      children: [
        {index: true, component: make(() => import('sentry/views/automations/new'))},
      ],
    },
    {
      path: ':automationId/',
      children: [
        {index: true, component: make(() => import('sentry/views/automations/detail'))},
        {path: 'edit/', component: make(() => import('sentry/views/automations/edit'))},
      ],
    },
  ],
};
