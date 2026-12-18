import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SentryRouteObject} from 'sentry/router/types';
import {SEER_AUTO_OPEN_HANDLE} from 'sentry/views/seerExplorer/autoOpen';

export const detectorRoutes: SentryRouteObject = {
  path: 'monitors/',
  children: [
    {
      index: true,
      component: make(() => import('sentry/views/detectors/list/allMonitors')),
      handle: SEER_AUTO_OPEN_HANDLE,
    },
    {
      path: 'new',
      children: [
        {index: true, component: make(() => import('sentry/views/detectors/new'))},
        {
          path: 'settings/',
          component: make(() => import('sentry/views/detectors/detectorNewSettings')),
        },
      ],
    },
    {
      path: ':detectorId/',
      children: [
        {index: true, component: make(() => import('sentry/views/detectors/detail'))},
        {path: 'edit/', component: make(() => import('sentry/views/detectors/edit'))},
      ],
    },
  ],
};
