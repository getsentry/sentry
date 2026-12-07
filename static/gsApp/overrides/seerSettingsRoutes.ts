import {t} from 'sentry/locale';
import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SentryRouteObject} from 'sentry/router/types';

export const seerSettingsRoutes = (): SentryRouteObject => ({
  path: 'seer/',
  name: t('Seer'),
  component: make(() => import('getsentry/views/seerAutomation/index')),
  children: [
    {
      // If legacy or seat-based is active, redirects to /seer/
      path: 'trial/',
      component: make(() => import('getsentry/views/seerAutomation/trial')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'link',
          label: t('Seer'),
          to: '/settings/:orgId/seer/',
        },
      },
      children: [
        {
          // Legacy onboarding, seat-based redirects to /seer/
          path: 'onboarding/',
          name: t('Setup Wizard'),
          component: make(
            () => import('getsentry/views/seerAutomation/onboarding/onboarding')
          ),
        },
        {
          path: 'connectors/',
          name: t('Connectors'),
          component: make(() => import('getsentry/views/seerAutomation/connectors')),
        },
        {
          // Legacy autofix page, redirects to /seer/projects/ if seat-based is active
          index: true,
          name: t('Seer Automation'),
          component: make(() => import('getsentry/views/seerAutomation/seerAutomation')),
        },
        {
          // Legacy orgs will skip this check
          component: make(() => import('getsentry/views/seerAutomation/scmRequired')),
          children: [
            {
              path: 'projects/',
              name: t('Autofix'),
              handle: {seerSection: 'autofix'},
              component: make(() => import('getsentry/views/seerAutomation/projects')),
              children: [
                {
                  handle: {
                    settingsBreadcrumb: {
                      type: 'link',
                      label: t('Autofix'),
                      to: '/settings/:orgId/seer/projects/',
                    },
                  },
                  children: [
                    {
                      path: ':projectSlug/',
                      name: t('Project Details'),
                      component: make(
                        () => import('getsentry/views/seerAutomation/projectFlyout')
                      ),
                    },
                    {
                      path: 'defaults/',
                      name: t('Defaults'),
                      component: make(
                        () => import('getsentry/views/seerAutomation/projectDefaults')
                      ),
                    },
                  ],
                },
              ],
            },
            {
              path: 'repos/',
              name: t('Code Review'),
              component: make(() => import('getsentry/views/seerAutomation/repos')),
              children: [
                {
                  handle: {
                    settingsBreadcrumb: {
                      type: 'link',
                      label: t('Code Review'),
                      to: '/settings/:orgId/seer/repos/',
                    },
                  },
                  children: [
                    {
                      path: ':repoId/',
                      name: t('Repository Details'),
                      component: make(
                        () => import('getsentry/views/seerAutomation/repoDetails')
                      ),
                    },
                    {
                      path: 'defaults/',
                      name: t('Defaults'),
                      component: make(
                        () => import('getsentry/views/seerAutomation/repoDefaults')
                      ),
                    },
                  ],
                },
              ],
            },
            {
              path: 'advanced/',
              name: t('Advanced Settings'),
              handle: {seerSection: 'advanced'},
              component: make(() => import('getsentry/views/seerAutomation/advanced')),
            },
          ],
        },
      ],
    },
  ],
});

export const seerProjectSettingsRoutes = (): SentryRouteObject => ({
  handle: {
    settingsBreadcrumb: {type: 'project', to: '/settings/:orgId/projects/:projectId/'},
    settingsProjectSwitch: {switchTo: '/settings/:orgId/projects/:projectId/seer/'},
  },
  path: 'seer/',
  name: t('Seer'),
  component: make(() => import('getsentry/views/seerAutomation/projectDetails')),
});
