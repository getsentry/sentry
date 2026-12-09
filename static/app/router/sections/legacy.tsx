import {routeHook} from 'sentry/router/routeHook';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {errorHandler} from 'sentry/utils/errorHandler';
import {redirectDeprecatedProjectRoute} from 'sentry/views/projects/redirectDeprecatedProjectRoute';

import {ProjectEventRedirect} from './shared';

export function routes(): SectionRoutes {
  const legacyOrganizationRootChildren: SentryRouteObject[] = [
    {path: '/organizations/:orgId/teams/new/', redirectTo: '/settings/:orgId/teams/'},
    {
      path: '/organizations/:orgId/',
      children: [
        routeHook('routes:legacy-organization-redirects'),
        {index: true, redirectTo: 'issues/'},
        {path: 'teams/', redirectTo: '/settings/:orgId/teams/'},
        {path: 'teams/your-teams/', redirectTo: '/settings/:orgId/teams/'},
        {path: 'teams/all-teams/', redirectTo: '/settings/:orgId/teams/'},
        {path: 'teams/:teamId/', redirectTo: '/settings/:orgId/teams/:teamId/'},
        {
          path: 'teams/:teamId/members/',
          redirectTo: '/settings/:orgId/teams/:teamId/members/',
        },
        {
          path: 'teams/:teamId/projects/',
          redirectTo: '/settings/:orgId/teams/:teamId/projects/',
        },
        {
          path: 'teams/:teamId/settings/',
          redirectTo: '/settings/:orgId/teams/:teamId/settings/',
        },
        {path: 'settings/', redirectTo: '/settings/:orgId/'},
        {path: 'api-keys/', redirectTo: '/settings/:orgId/api-keys/'},
        {path: 'api-keys/:apiKey/', redirectTo: '/settings/:orgId/api-keys/:apiKey/'},
        {path: 'members/', redirectTo: '/settings/:orgId/members/'},
        {path: 'members/:memberId/', redirectTo: '/settings/:orgId/members/:memberId/'},
        {path: 'rate-limits/', redirectTo: '/settings/:orgId/rate-limits/'},
        {path: 'repos/', redirectTo: '/settings/:orgId/repos/'},
        {path: 'user-feedback/', redirectTo: '/organizations/:orgId/issues/feedback/'},
      ],
    },
  ];
  const legacyOrganizationRootRoutes: SentryRouteObject = {
    children: legacyOrganizationRootChildren,
  };

  const gettingStartedChildren: SentryRouteObject[] = [
    {
      path: '/getting-started/:projectId/',
      redirectTo: '/projects/:projectId/getting-started/',
      customerDomainOnlyRoute: true,
    },
    {
      path: '/getting-started/:projectId/:platform/',
      redirectTo: '/projects/:projectId/getting-started/',
      customerDomainOnlyRoute: true,
    },
    {
      path: '/:orgId/:projectId/getting-started/',
      redirectTo: '/organizations/:orgId/projects/:projectId/getting-started/',
    },
    {
      path: '/:orgId/:projectId/getting-started/:platform/',
      redirectTo: '/organizations/:orgId/projects/:projectId/getting-started/',
    },
  ];
  const gettingStartedRoutes: SentryRouteObject = {children: gettingStartedChildren};

  // Support for deprecated URLs (pre-Sentry 10). We just redirect users to new
  // canonical URLs.
  //
  // XXX(epurkhiser): Can these be moved over to the legacyOrgRedirects routes,
  // or do these need to be nested into the OrganizationLayout tree?
  const legacyOrgRedirectChildren: SentryRouteObject[] = [
    {
      index: true,
      component: errorHandler(
        redirectDeprecatedProjectRoute(
          ({orgId, projectId}) => `/organizations/${orgId}/issues/?project=${projectId}`
        )
      ),
    },
    {path: 'events/:eventId/', component: ProjectEventRedirect},
  ];
  const legacyOrgRedirects: SentryRouteObject = {
    path: '/:orgId/:projectId/',
    children: legacyOrgRedirectChildren,
  };

  const legacyRedirectRoutes: SentryRouteObject = {
    path: '/:orgId/',
    children: [
      {index: true, redirectTo: '/organizations/:orgId/'},
      {
        path: ':projectId/settings/',
        children: [
          {path: 'teams/', redirectTo: '/settings/:orgId/projects/:projectId/teams/'},
          {path: 'alerts/', redirectTo: '/settings/:orgId/projects/:projectId/alerts/'},
          {
            path: 'alerts/rules/',
            redirectTo: '/settings/:orgId/projects/:projectId/alerts/rules/',
          },
          {
            path: 'alerts/rules/new/',
            redirectTo: '/settings/:orgId/projects/:projectId/alerts/rules/new/',
          },
          {
            path: 'alerts/rules/:ruleId/',
            redirectTo: '/settings/:orgId/projects/:projectId/alerts/rules/:ruleId/',
          },
          {
            path: 'environments/',
            redirectTo: '/settings/:orgId/projects/:projectId/environments/',
          },
          {
            path: 'environments/hidden/',
            redirectTo: '/settings/:orgId/projects/:projectId/environments/hidden/',
          },
          {
            path: 'tags/',
            redirectTo: '/settings/projects/:orgId/projects/:projectId/tags/',
          },
          {
            path: 'release-tracking/',
            redirectTo: '/settings/:orgId/projects/:projectId/release-tracking/',
          },
          {
            path: 'ownership/',
            redirectTo: '/settings/:orgId/projects/:projectId/ownership/',
          },
          {path: 'data-forwarding/', redirectTo: '/settings/:orgId/data-forwarding/'},
          {
            path: 'debug-symbols/',
            redirectTo: '/settings/:orgId/projects/:projectId/debug-symbols/',
          },
          {path: 'filters/', redirectTo: '/settings/:orgId/projects/:projectId/filters/'},
          {path: 'keys/', redirectTo: '/settings/:orgId/projects/:projectId/keys/'},
          {
            path: 'keys/:keyId/',
            redirectTo: '/settings/:orgId/projects/:projectId/keys/:keyId/',
          },
          {
            path: 'user-feedback/',
            redirectTo: '/settings/:orgId/projects/:projectId/user-feedback/',
          },
          {
            path: 'security-headers/',
            redirectTo: '/settings/:orgId/projects/:projectId/security-headers/',
          },
          {
            path: 'security-headers/csp/',
            redirectTo: '/settings/:orgId/projects/:projectId/security-headers/csp/',
          },
          {
            path: 'integrations/:providerKey/',
            redirectTo: '/settings/:orgId/projects/:projectId/integrations/:providerKey/',
          },
        ],
      },
      {
        path: ':projectId/group/:groupId/',
        redirectTo: '/organizations/:orgId/issues/:groupId/',
      },
      {
        path: ':projectId/issues/:groupId/',
        redirectTo: '/organizations/:orgId/issues/:groupId/',
      },
      {
        path: ':projectId/issues/:groupId/events/',
        redirectTo: '/organizations/:orgId/issues/:groupId/events/',
      },
      {
        path: ':projectId/issues/:groupId/events/:eventId/',
        redirectTo: '/organizations/:orgId/issues/:groupId/events/:eventId/',
      },
      {
        path: ':projectId/issues/:groupId/tags/',
        redirectTo: '/organizations/:orgId/issues/:groupId/tags/',
      },
      {
        path: ':projectId/issues/:groupId/tags/:tagKey/',
        redirectTo: '/organizations/:orgId/issues/:groupId/tags/:tagKey/',
      },
      {
        path: ':projectId/issues/:groupId/feedback/',
        redirectTo: '/organizations/:orgId/issues/:groupId/feedback/',
      },
      {
        path: ':projectId/issues/:groupId/similar/',
        redirectTo: '/organizations/:orgId/issues/:groupId/similar/',
      },
      {
        path: ':projectId/issues/:groupId/merged/',
        redirectTo: '/organizations/:orgId/issues/:groupId/merged/',
      },
    ],
  };

  return {
    org: [gettingStartedRoutes, legacyOrganizationRootRoutes, legacyOrgRedirects],
    app: [legacyRedirectRoutes],
  };
}
