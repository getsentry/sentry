import {t} from 'sentry/locale';
import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';

export function routes(): SectionRoutes {
  const adminManageChildren: SentryRouteObject[] = [
    {
      index: true,
      name: t('Environment'),
      component: make(() => import('sentry/views/admin/adminEnvironment')),
    },
    {
      path: 'relays/',
      name: t('Relays'),
      component: make(() => import('sentry/views/admin/adminRelays')),
    },
    {
      path: 'organizations/',
      name: t('Organizations'),
      component: make(() => import('sentry/views/admin/adminOrganizations')),
    },
    {
      path: 'projects/',
      name: t('Projects'),
      component: make(() => import('sentry/views/admin/adminProjects')),
    },
    {
      path: 'settings/',
      name: t('Settings'),
      component: make(() => import('sentry/views/admin/adminSettings')),
    },
    {
      path: 'users/',
      name: t('Users'),
      children: [
        {index: true, component: make(() => import('sentry/views/admin/adminUsers'))},
        {
          handle: {
            settingsBreadcrumb: {type: 'link', label: t('Users'), to: '/manage/users/'},
          },
          path: ':id',
          name: t('Details'),
          component: make(() => import('sentry/views/admin/adminUserEdit')),
        },
      ],
    },
    {
      path: 'status/mail/',
      name: t('Mail'),
      component: make(() => import('sentry/views/admin/adminMail')),
    },
    {
      path: 'status/environment/',
      name: t('Environment'),
      component: make(() => import('sentry/views/admin/adminEnvironment')),
    },
    {
      path: 'status/packages/',
      name: t('Packages'),
      component: make(() => import('sentry/views/admin/adminPackages')),
    },
    {
      path: 'status/warnings/',
      name: t('Warnings'),
      component: make(() => import('sentry/views/admin/adminWarnings')),
    },
  ];

  // These are the "manage" pages. For sentry.io, these are _different_ from
  // the SaaS admin routes in getsentry.
  const adminManageRoutes: SentryRouteObject = {
    handle: {settingsBreadcrumb: {type: 'link', label: t('Settings'), to: '/manage/'}},
    path: '/manage/',
    name: t('Settings'),
    component: make(() => import('sentry/views/admin/adminLayout')),
    children: adminManageChildren,
  };

  return {org: [adminManageRoutes]};
}
