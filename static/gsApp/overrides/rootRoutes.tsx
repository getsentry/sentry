import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SentryRouteObject} from 'sentry/router/types';
import {errorHandler} from 'sentry/utils/errorHandler';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';

// Only the checkout pages are wrapped in this
const OrganizationSubscriptionContext = make(() =>
  import('getsentry/components/organizationSubscriptionContext').then(module => ({
    default: module.OrganizationSubscriptionContext,
  }))
);

export const rootRoutes = (): SentryRouteObject => ({
  children: [
    {
      path: '/checkout/',
      component: withDomainRequired(errorHandler(OrganizationSubscriptionContext)),
      customerDomainOnlyRoute: true,
      children: [
        {index: true, component: make(() => import('getsentry/views/decideCheckout'))},
      ],
    },
    {
      path: '/checkout/:orgId/',
      component: withDomainRedirect(errorHandler(OrganizationSubscriptionContext)),
      children: [
        {index: true, component: make(() => import('getsentry/views/decideCheckout'))},
      ],
    },
  ],
});
