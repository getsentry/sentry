import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SentryRouteObject} from 'sentry/router/types';

/**
 * Routes rendered in the branded auth layout, beside login and registration.
 */
export const authRoutes = (): SentryRouteObject => ({
  children: [
    {
      path: 'auth/signup/social/',
      component: make(() => import('getsentry/views/socialSignup')),
    },
  ],
});
