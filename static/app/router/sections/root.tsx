import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {errorHandler} from 'sentry/utils/errorHandler';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';
import {OrganizationContainerRoute} from 'sentry/views/organizationContainer';

export function routes(): SectionRoutes {
  const rootChildren: SentryRouteObject[] = [
    {
      path: '/account/settings/wizard/:wizardHash/',
      component: make(() => import('sentry/views/setupWizard/route')),
    },
    {
      path: '/accept-transfer/',
      component: make(() => import('sentry/views/acceptProjectTransfer')),
    },
    {
      component: errorHandler(OrganizationContainerRoute),
      children: [
        {
          path: '/extensions/:integrationSlug/link/',
          component: make(() => import('sentry/views/integrationOrganizationLink')),
        },
      ],
    },
    {
      path: '/sentry-apps/:sentryAppSlug/external-install/',
      component: make(() => import('sentry/views/sentryAppExternalInstallation')),
    },
    {path: '/account/', redirectTo: '/settings/account/details/'},
    // Add redirect from old user feedback to new feedback
    {path: '/user-feedback/', redirectTo: '/issues/feedback/'},
    {
      path: '/organizations/new/',
      component: make(() => import('sentry/views/organizationCreate/layout')),
      children: [
        {index: true, component: make(() => import('sentry/views/organizationCreate'))},
      ],
    },
    {
      path: '/data-export/:dataExportId',
      component: make(() => import('sentry/views/dataExport/dataDownload')),
      withOrgPath: true,
    },
    {
      component: errorHandler(OrganizationContainerRoute),
      children: [
        {
          path: '/disabled-member/',
          component: make(() => import('sentry/views/disabledMember')),
          withOrgPath: true,
        },
      ],
    },
    {
      path: '/restore/',
      component: make(() => import('sentry/views/organizationRestore')),
      customerDomainOnlyRoute: true,
    },
    {
      path: '/organizations/:orgId/restore/',
      component: make(() => import('sentry/views/organizationRestore')),
    },
    {
      path: '/relocation/',
      component: make(() => import('sentry/views/relocation')),
      children: [
        {index: true, redirectTo: 'get-started/'},
        {path: ':step/', component: make(() => import('sentry/views/relocation'))},
      ],
    },
    {
      path: '/onboarding/',
      redirectTo: '/onboarding/welcome/',
      customerDomainOnlyRoute: true,
    },
    {
      path: '/onboarding/:step/',
      component: errorHandler(withDomainRequired(OrganizationContainerRoute)),
      customerDomainOnlyRoute: true,
      children: [
        {
          component: make(() => import('sentry/views/onboarding/layout')),
          children: [
            {
              index: true,
              component: make(() => import('sentry/views/onboarding/onboarding')),
            },
          ],
        },
      ],
    },
    {path: '/onboarding/:orgId/', redirectTo: '/onboarding/:orgId/welcome/'},
    {
      path: '/onboarding/:orgId/:step/',
      component: withDomainRedirect(errorHandler(OrganizationContainerRoute)),
      children: [
        {
          component: make(() => import('sentry/views/onboarding/layout')),
          children: [
            {
              index: true,
              component: make(() => import('sentry/views/onboarding/onboarding')),
            },
          ],
        },
      ],
    },
    {
      path: '/scraps/*',
      withOrgPath: true,
      // eslint-disable-next-line boundaries/dependencies -- storybook entrypoint
      component: make(() => import('sentry/stories/view/index')),
    },
    {
      path: '/stories/*',
      withOrgPath: true,
      // A redirectTo cannot preserve the wildcard deep link, query, or hash.
      // eslint-disable-next-line boundaries/dependencies -- storybook redirect
      component: make(() => import('sentry/stories/view/legacyStoriesRedirect')),
    },
    {
      path: '/debug/notifications/:notificationSource?/',
      // eslint-disable-next-line boundaries/dependencies -- debug tools entrypoint
      component: make(() => import('sentry/debug/notifications/views/index')),
      withOrgPath: true,
    },
  ];

  return {root: rootChildren};
}
