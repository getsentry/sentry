import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';

export function routes(): SectionRoutes {
  const publicRootChildren: SentryRouteObject[] = [
    {path: '/share/group/:shareId/', redirectTo: '/share/issue/:shareId/'},
    {
      path: '/share/issue/:shareId/',
      component: make(() => import('sentry/views/sharedGroupDetails')),
    },
    {
      path: '/organizations/:orgId/share/issue/:shareId/',
      component: make(() => import('sentry/views/sharedGroupDetails')),
    },
    {
      path: '/unsubscribe/project/:id/',
      component: make(() => import('sentry/views/unsubscribe/project')),
      customerDomainOnlyRoute: true,
    },
    {
      path: '/unsubscribe/:orgId/project/:id/',
      component: make(() => import('sentry/views/unsubscribe/project')),
    },
    {
      path: '/unsubscribe/issue/:id/',
      component: make(() => import('sentry/views/unsubscribe/issue')),
      customerDomainOnlyRoute: true,
    },
    {
      path: '/unsubscribe/:orgId/issue/:id/',
      component: make(() => import('sentry/views/unsubscribe/issue')),
    },
    {
      path: '/join-request/',
      component: withDomainRequired(
        make(() => import('sentry/views/organizationJoinRequest'))
      ),
      customerDomainOnlyRoute: true,
    },
    {
      path: '/join-request/:orgId/',
      component: withDomainRedirect(
        make(() => import('sentry/views/organizationJoinRequest'))
      ),
    },
  ];

  return {public: publicRootChildren};
}
