import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SentryRouteObject} from 'sentry/router/types';
import {errorHandler} from 'sentry/utils/errorHandler';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';

import {OrganizationSubscriptionContext} from 'getsentry/components/organizationSubscriptionContext';

const checkoutPages: SentryRouteObject[] = [
  {index: true, component: make(() => import('getsentry/views/decideCheckout'))},
  {
    path: 'setup/',
    component: make(
      () => import('getsentry/views/amCheckout/postPaymentSetup/postPaymentSetupPage')
    ),
  },
];

export const rootRoutes = (): SentryRouteObject => ({
  children: [
    {
      path: '/checkout/',
      component: withDomainRequired(errorHandler(OrganizationSubscriptionContext)),
      customerDomainOnlyRoute: true,
      children: checkoutPages,
    },
    {
      path: '/checkout/:orgId/',
      component: withDomainRedirect(errorHandler(OrganizationSubscriptionContext)),
      children: checkoutPages,
    },
  ],
});
