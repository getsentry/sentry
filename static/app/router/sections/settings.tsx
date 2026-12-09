import {Outlet} from 'react-router';

import {t} from 'sentry/locale';
import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import {routeHook} from 'sentry/router/routeHook';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';
import {
  EDIT_SERVICE_ACCOUNT_PATH,
  NEW_SERVICE_ACCOUNT_PATH,
  SERVICE_ACCOUNTS_PATH,
} from 'sentry/views/settings/organizationServiceAccounts/paths';

import {makeStatsChildren} from './stats';

const SettingsWrapper = make(() =>
  import('sentry/views/settings/components/settingsWrapper').then(m => ({
    default: m.SettingsWrapper,
  }))
);

function NoOp() {
  return <Outlet />;
}

export function routes(): SectionRoutes {
  const accountSettingsChildren: SentryRouteObject[] = [
    {index: true, redirectTo: 'details/'},
    {
      path: 'details/',
      name: t('Details'),
      component: make(() => import('sentry/views/settings/account/accountDetails')),
    },
    {
      path: 'appearance/',
      name: t('Appearance'),
      component: make(() => import('sentry/views/settings/account/accountAppearance')),
    },
    {
      path: 'notifications/',
      name: t('Notifications'),
      children: [
        {
          index: true,
          component: make(
            () =>
              import('sentry/views/settings/account/notifications/notificationSettingsController')
          ),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Notifications'),
              to: '/settings/account/notifications/',
            },
          },
          path: ':fineTuneType/',
          name: t('Fine Tune Alerts'),
          component: make(
            () =>
              import('sentry/views/settings/account/accountNotificationFineTuningController')
          ),
        },
      ],
    },
    {
      path: 'emails/',
      name: t('Emails'),
      component: make(() => import('sentry/views/settings/account/accountEmails')),
    },
    {
      path: 'merge-accounts/',
      name: t('Merge Accounts'),
      component: make(() => import('sentry/views/settings/account/mergeAccounts')),
    },
    {
      path: 'authorizations/',
      name: t('Authorized Applications'),
      component: make(
        () => import('sentry/views/settings/account/accountAuthorizations')
      ),
    },
    {
      path: 'security/',
      name: t('Security'),
      children: [
        {
          component: make(
            () =>
              import('sentry/views/settings/account/accountSecurity/accountSecurityWrapper')
          ),
          children: [
            {
              index: true,
              component: make(
                () => import('sentry/views/settings/account/accountSecurity')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'link',
                  label: t('Security'),
                  to: '/settings/account/security/',
                },
              },
              children: [
                {
                  path: 'session-history/',
                  name: t('Session History'),
                  component: make(
                    () =>
                      import('sentry/views/settings/account/accountSecurity/sessionHistory')
                  ),
                },
                {
                  path: 'mfa/:authId/',
                  name: t('Details'),
                  component: make(
                    () =>
                      import('sentry/views/settings/account/accountSecurity/accountSecurityDetails')
                  ),
                },
              ],
            },
          ],
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Security'),
              to: '/settings/account/security/',
            },
          },
          path: 'mfa/:authId/enroll/',
          name: t('Enroll'),
          component: make(
            () =>
              import('sentry/views/settings/account/accountSecurity/accountSecurityEnroll')
          ),
        },
      ],
    },
    {
      path: 'subscriptions/',
      name: t('Subscriptions'),
      component: make(() => import('sentry/views/settings/account/accountSubscriptions')),
    },
    {
      path: 'identities/',
      name: t('Identities'),
      component: make(() => import('sentry/views/settings/account/accountIdentities')),
    },
    {
      path: 'api/',
      name: t('API'),
      children: [
        {index: true, redirectTo: 'auth-tokens/'},
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('API'),
              to: '/settings/account/api/',
            },
          },
          children: [
            {
              path: 'auth-tokens/',
              name: t('Personal Tokens'),
              children: [
                {
                  index: true,
                  component: make(
                    () => import('sentry/views/settings/account/apiTokens')
                  ),
                },
                {
                  handle: {
                    settingsBreadcrumb: {
                      type: 'link',
                      label: t('Personal Tokens'),
                      to: '/settings/account/api/auth-tokens/',
                    },
                  },
                  children: [
                    {
                      path: 'new-token/',
                      name: t('Create Personal Token'),
                      component: make(
                        () => import('sentry/views/settings/account/apiNewToken')
                      ),
                    },
                    {
                      path: ':tokenId/',
                      name: t('Edit Personal Token'),
                      component: make(
                        () => import('sentry/views/settings/account/apiTokenDetails')
                      ),
                    },
                  ],
                },
              ],
            },
            {
              path: 'applications/',
              name: t('Applications'),
              children: [
                {
                  index: true,
                  component: make(
                    () => import('sentry/views/settings/account/apiApplications')
                  ),
                },
                {
                  handle: {
                    settingsBreadcrumb: {
                      type: 'link',
                      label: t('Applications'),
                      to: '/settings/account/api/applications/',
                    },
                  },
                  path: ':appId/',
                  name: t('Details'),
                  component: make(
                    () => import('sentry/views/settings/account/apiApplications/details')
                  ),
                },
              ],
            },
          ],
        },
      ],
    },
    {
      path: 'close-account/',
      name: t('Close Account'),
      component: make(() => import('sentry/views/settings/account/accountClose')),
    },
  ];
  const accountSettingsRoutes: SentryRouteObject = {
    handle: {
      settingsBreadcrumb: {type: 'link', label: t('Account'), to: '/settings/account/'},
    },
    path: 'account/',
    name: t('Account'),
    component: make(() => import('sentry/views/settings/account/accountSettingsLayout')),
    children: accountSettingsChildren,
  };

  const projectSettingsChildren: SentryRouteObject[] = [
    routeHook('routes:project-settings'),
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {switchTo: '/settings/:orgId/projects/:projectId/'},
      },
      index: true,
      name: t('General'),
      component: make(() => import('sentry/views/settings/projectGeneralSettings')),
    },
    {path: 'install/', redirectTo: '/projects/:projectId/getting-started/'},
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {switchTo: '/settings/:orgId/projects/:projectId/teams/'},
      },
      path: 'teams/',
      name: t('Teams'),
      component: make(() => import('sentry/views/settings/project/projectTeams')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {switchTo: '/settings/:orgId/projects/:projectId/alerts/'},
      },
      path: 'alerts/',
      name: t('Alerts'),
      component: make(() => import('sentry/views/settings/projectAlerts')),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/projectAlerts/settings')),
        },
        {path: 'new/', redirectTo: '/organizations/:orgId/alerts/:projectId/new/'},
        {path: 'rules/', redirectTo: '/organizations/:orgId/monitors/'},
        {path: 'rules/new/', redirectTo: '/organizations/:orgId/alerts/:projectId/new/'},
        {
          path: 'metric-rules/new/',
          redirectTo: '/organizations/:orgId/alerts/:projectId/new/',
        },
        {
          path: 'rules/:ruleId/',
          redirectTo: '/organizations/:orgId/alerts/rules/:projectId/:ruleId/',
        },
        {
          path: 'metric-rules/:ruleId/',
          redirectTo: '/organizations/:orgId/alerts/metric-rules/:projectId/:ruleId/',
        },
      ],
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/attributes/',
        },
      },
      path: 'attributes/',
      name: t('Attributes'),
      children: [
        {
          index: true,
          component: make(
            () => import('sentry/views/settings/project/projectAttributes')
          ),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Attributes'),
              to: '/settings/:orgId/projects/:projectId/attributes/',
            },
          },
          path: ':attributeType/:attributeName/',
          name: t('Attribute Details'),
          component: make(
            () => import('sentry/views/settings/project/projectAttributeDetails')
          ),
        },
      ],
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {switchTo: '/settings/:orgId/projects/:projectId/tags/'},
      },
      path: 'tags/',
      name: t('Tags & Context'),
      component: make(() => import('sentry/views/settings/projectTags')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/environments/',
        },
      },
      path: 'environments/',
      name: t('Environments'),
      component: make(() => import('sentry/views/settings/project/projectEnvironments')),
      children: [{index: true}, {path: 'hidden/'}],
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/ownership/',
        },
      },
      path: 'ownership/',
      name: t('Ownership Rules'),
      component: make(() => import('sentry/views/settings/project/projectOwnership')),
    },
    {path: 'data-forwarding/', redirectTo: '/settings/:orgId/data-forwarding/'},
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/user-feedback/',
        },
      },
      path: 'user-feedback/',
      name: t('Feedback'),
      component: make(() => import('sentry/views/settings/projectUserFeedback')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/toolbar/',
        },
      },
      path: 'toolbar/',
      name: t('Developer Toolbar'),
      component: make(() => import('sentry/views/settings/project/projectToolbar')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/filters/',
        },
      },
      path: 'filters/',
      name: t('Inbound Filters'),
      component: make(() => import('sentry/views/settings/project/projectFilters')),
      children: [{index: true, redirectTo: 'data-filters/'}, {path: ':filterType/'}],
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/security-and-privacy/',
        },
      },
      path: 'security-and-privacy/',
      name: t('Security & Privacy'),
      children: [
        {
          index: true,
          component: make(
            () => import('sentry/views/settings/projectSecurityAndPrivacy')
          ),
        },
        {
          path: 'advanced-data-scrubbing/:scrubbingId/',
          component: make(
            () => import('sentry/views/settings/projectSecurityAndPrivacy')
          ),
        },
      ],
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/issue-grouping/',
        },
      },
      path: 'issue-grouping/',
      name: t('Issue Grouping'),
      component: make(() => import('sentry/views/settings/projectIssueGrouping')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/debug-symbols/',
        },
      },
      path: 'debug-symbols/',
      name: t('Debug Information Files'),
      component: make(() => import('sentry/views/settings/projectDebugFiles')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/symbolication-errors/',
        },
      },
      path: 'symbolication-errors/',
      name: t('Symbolication Errors'),
      component: make(() => import('sentry/views/settings/projectSymbolicationErrors')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/proguard/',
        },
      },
      path: 'proguard/',
      name: t('ProGuard Mappings'),
      component: make(() => import('sentry/views/settings/projectProguard')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/source-maps/',
        },
      },
      path: 'source-maps/',
      name: t('Source Maps'),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/projectSourceMaps')),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Source Maps'),
              to: '/settings/:orgId/projects/:projectId/source-maps/',
            },
          },
          path: ':bundleId/',
          name: t('Source Map Uploads'),
          component: make(() => import('sentry/views/settings/projectSourceMaps')),
        },
        {path: 'source-maps/artifact-bundles/', redirectTo: 'source-maps/'},
        {path: 'source-maps/release-bundles/', redirectTo: 'source-maps/'},
      ],
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/performance/',
        },
      },
      path: 'performance/',
      name: t('Performance'),
      component: make(() => import('sentry/views/settings/projectPerformance')),
    },
    {path: 'dynamic-sampling/', redirectTo: 'performance/'},
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/replays/',
        },
      },
      path: 'replays/',
      name: t('Replays'),
      component: make(() => import('sentry/views/settings/project/projectReplays')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {switchTo: '/settings/:orgId/projects/:projectId/logs/'},
      },
      path: 'logs/',
      name: t('Logs'),
      component: make(() => import('sentry/views/settings/project/projectLogs')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/playstation/',
        },
      },
      path: 'playstation/',
      name: t('PlayStation'),
      component: make(() => import('sentry/views/settings/project/tempest')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/mobile-builds/',
        },
      },
      path: 'mobile-builds/',
      name: t('Mobile Builds'),
      component: make(() => import('sentry/views/settings/project/preprod')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/snapshots/',
        },
      },
      path: 'snapshots/',
      name: t('Snapshots'),
      component: make(() => import('sentry/views/settings/project/preprod/snapshots')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {switchTo: '/settings/:orgId/projects/:projectId/keys/'},
      },
      path: 'keys/',
      name: t('Client Keys'),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/project/projectKeys/list')),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Client Keys'),
              to: '/settings/:orgId/projects/:projectId/keys/',
            },
          },
          path: ':keyId/',
          name: t('Details'),
          component: make(
            () => import('sentry/views/settings/project/projectKeys/details')
          ),
        },
      ],
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/loader-script/',
        },
      },
      path: 'loader-script/',
      name: t('Loader Script'),
      component: make(() => import('sentry/views/settings/project/loaderScript')),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/release-tracking/',
        },
      },
      path: 'release-tracking/',
      name: t('Release Tracking'),
      component: make(
        () => import('sentry/views/settings/project/projectReleaseTracking')
      ),
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/security-headers/',
        },
      },
      path: 'security-headers/',
      name: t('Security Headers'),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/projectSecurityHeaders')),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Security Headers'),
              to: '/settings/:orgId/projects/:projectId/security-headers/',
            },
          },
          path: 'csp/',
          name: t('Content Security Policy'),
          component: make(
            () => import('sentry/views/settings/projectSecurityHeaders/csp')
          ),
        },
      ],
    },
    {
      path: 'csp/',
      redirectTo: '/settings/:orgId/projects/:projectId/security-headers/csp/',
    },
    {
      handle: {
        settingsBreadcrumb: {
          type: 'project',
          to: '/settings/:orgId/projects/:projectId/',
        },
        settingsProjectSwitch: {
          switchTo: '/settings/:orgId/projects/:projectId/legacy-webhooks/',
        },
      },
      path: 'legacy-webhooks/',
      name: t('Webhooks'),
      component: make(
        () => import('sentry/views/settings/projectPlugins/legacyWebhookDetails')
      ),
    },
  ];
  const projectSettingsRoutes: SentryRouteObject = {
    path: 'projects/:projectId/',
    name: t('Project'),
    component: make(() => import('sentry/views/settings/project/projectSettingsLayout')),
    children: projectSettingsChildren,
  };

  const statsChildren = makeStatsChildren();
  const orgSettingsChildren: SentryRouteObject[] = [
    routeHook('routes:org-settings'),
    {
      index: true,
      name: t('General'),
      component: make(() => import('sentry/views/settings/organizationGeneralSettings')),
    },
    {
      path: 'organization/',
      name: t('General'),
      component: make(() => import('sentry/views/settings/organizationGeneralSettings')),
    },
    {
      path: 'projects/',
      name: t('Projects'),
      component: make(() => import('sentry/views/settings/organizationProjects')),
    },
    {
      path: 'api-keys/',
      name: t('API Key'),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/organizationApiKeys')),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('API Key'),
              to: '/settings/:orgId/api-keys/',
            },
          },
          path: ':apiKey/',
          name: t('Details'),
          component: make(
            () =>
              import('sentry/views/settings/organizationApiKeys/organizationApiKeyDetails')
          ),
        },
      ],
    },
    {
      path: 'audit-log/',
      name: t('Audit Log'),
      component: make(() => import('sentry/views/settings/organizationAuditLog')),
    },
    {
      path: 'auth/',
      name: t('Auth Providers'),
      component: make(() => import('sentry/views/settings/organizationAuth')),
    },
    {path: 'members/requests', redirectTo: '../members/'},
    {
      path: 'members/',
      name: t('Members'),
      children: [
        {
          index: true,
          component: make(
            () =>
              import('sentry/views/settings/organizationMembers/organizationMembersList')
          ),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Members'),
              to: '/settings/:orgId/members/',
            },
          },
          path: ':memberId/',
          name: t('Details'),
          component: make(
            () =>
              import('sentry/views/settings/organizationMembers/organizationMemberDetail')
          ),
        },
      ],
    },
    {
      path: SERVICE_ACCOUNTS_PATH,
      name: t('Service Accounts'),
      children: [
        {
          component: make(
            () =>
              import('sentry/views/settings/organizationServiceAccounts/serviceAccountsLayout')
          ),
          children: [
            {
              index: true,
              component: make(
                () => import('sentry/views/settings/organizationServiceAccounts')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'link',
                  label: t('Service Accounts'),
                  to: `/settings/:orgId/${SERVICE_ACCOUNTS_PATH}`,
                },
              },
              children: [
                {
                  path: NEW_SERVICE_ACCOUNT_PATH,
                  name: t('New Service Account'),
                  component: make(
                    () =>
                      import('sentry/views/settings/organizationServiceAccounts/newServiceAccount')
                  ),
                },
                {
                  path: ':serviceAccountId/',
                  name: t('Service Account'),
                  component: make(
                    () =>
                      import('sentry/views/settings/organizationServiceAccounts/serviceAccountDetails')
                  ),
                },
                {
                  path: `:serviceAccountId/${EDIT_SERVICE_ACCOUNT_PATH}`,
                  name: t('Edit Service Account'),
                  component: make(
                    () =>
                      import('sentry/views/settings/organizationServiceAccounts/editServiceAccount')
                  ),
                },
              ],
            },
          ],
        },
      ],
    },
    {
      path: 'relay/',
      name: t('Relay'),
      component: make(() => import('sentry/views/settings/organizationRelay')),
    },
    {
      path: 'repos/',
      name: t('Repositories'),
      component: make(() => import('sentry/views/settings/organizationRepositories')),
    },
    {
      path: 'settings/',
      component: make(() => import('sentry/views/settings/organizationGeneralSettings')),
    },
    {
      path: 'security-and-privacy/',
      name: t('Security & Privacy'),
      children: [
        {
          index: true,
          component: make(
            () => import('sentry/views/settings/organizationSecurityAndPrivacy')
          ),
        },
        {
          path: 'advanced-data-scrubbing/:scrubbingId/',
          component: make(
            () => import('sentry/views/settings/organizationSecurityAndPrivacy')
          ),
        },
      ],
    },
    {
      path: 'teams/',
      name: t('Teams'),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/organizationTeams')),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Teams'),
              to: '/settings/:orgId/teams/',
            },
          },
          path: ':teamId/',
          name: t('Team'),
          component: make(
            () => import('sentry/views/settings/organizationTeams/teamDetails')
          ),
          children: [
            {index: true, redirectTo: 'members/'},
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'team',
                  to: '/settings/:orgId/teams/:teamId/',
                  switchTo: '/settings/:orgId/teams/:teamId/members/',
                },
              },
              path: 'members/',
              name: t('Members'),
              component: make(
                () => import('sentry/views/settings/organizationTeams/teamMembers')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'team',
                  to: '/settings/:orgId/teams/:teamId/',
                  switchTo: '/settings/:orgId/teams/:teamId/notifications/',
                },
              },
              path: 'notifications/',
              name: t('Notifications'),
              component: make(
                () => import('sentry/views/settings/organizationTeams/teamNotifications')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'team',
                  to: '/settings/:orgId/teams/:teamId/',
                  switchTo: '/settings/:orgId/teams/:teamId/projects/',
                },
              },
              path: 'projects/',
              name: t('Projects'),
              component: make(
                () => import('sentry/views/settings/organizationTeams/teamProjects')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'team',
                  to: '/settings/:orgId/teams/:teamId/',
                  switchTo: '/settings/:orgId/teams/:teamId/settings/',
                },
              },
              path: 'settings/',
              name: t('Settings'),
              component: make(
                () => import('sentry/views/settings/organizationTeams/teamSettings')
              ),
            },
          ],
        },
      ],
    },
    {path: 'plugins/', redirectTo: 'integrations/'},
    {path: 'sentry-apps/', redirectTo: 'integrations/'},
    {
      path: 'sentry-apps/',
      name: t('Integrations'),
      children: [
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Integrations'),
              to: '/settings/:orgId/sentry-apps/',
            },
          },
          children: [
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'sentry-app',
                  to: '/settings/:orgId/sentry-apps/:integrationSlug/',
                  switchTo: '/settings/:orgId/integrations/:providerKey/',
                },
              },
              path: ':integrationSlug',
              name: t('Details'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationIntegrations/sentryAppDetailedView')
              ),
            },
          ],
        },
      ],
    },
    {path: 'document-integrations/', redirectTo: 'integrations/'},
    {
      path: 'document-integrations/',
      name: t('Integrations'),
      children: [
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Integrations'),
              to: '/settings/:orgId/document-integrations/',
            },
          },
          path: ':integrationSlug',
          name: t('Details'),
          component: make(
            () =>
              import('sentry/views/settings/organizationIntegrations/docIntegrationDetailedView')
          ),
        },
      ],
    },
    {
      path: 'integrations/',
      name: t('Integrations'),
      children: [
        {
          index: true,
          component: make(
            () =>
              import('sentry/views/settings/organizationIntegrations/integrationListDirectory')
          ),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Integrations'),
              to: '/settings/:orgId/integrations/',
            },
          },
          children: [
            {
              path: 'legacy-webhooks/',
              name: t('Webhooks'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationIntegrations/webhookDetailedView')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'integration',
                  to: '/settings/:orgId/integrations/:integrationSlug/',
                  switchTo: '/settings/:orgId/integrations/:providerKey/',
                },
              },
              path: ':integrationSlug',
              name: t('Integration Details'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationIntegrations/integrationDetailedView')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'integration',
                  to: '/settings/:orgId/integrations/:providerKey/',
                  switchTo: '/settings/:orgId/integrations/:providerKey/',
                },
              },
              path: ':providerKey/:integrationId/',
              name: t('Configure Integration'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationIntegrations/configureIntegration')
              ),
            },
          ],
        },
      ],
    },
    {
      path: 'developer-settings/',
      name: t('Custom Integrations'),
      children: [
        {
          index: true,
          component: make(
            () => import('sentry/views/settings/organizationDeveloperSettings')
          ),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Custom Integrations'),
              to: '/settings/:orgId/developer-settings/',
            },
          },
          children: [
            {
              path: 'new-public/',
              name: t('Create Integration'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationDeveloperSettings/sentryApplicationDetails')
              ),
            },
            {
              path: 'new-internal/',
              name: t('Create Integration'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationDeveloperSettings/sentryApplicationDetails')
              ),
            },
            {
              path: ':appSlug/',
              name: t('Edit Integration'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationDeveloperSettings/sentryApplicationDetails')
              ),
            },
            {
              path: ':appSlug/dashboard/',
              name: t('Integration Dashboard'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationDeveloperSettings/sentryApplicationDashboard')
              ),
            },
          ],
        },
      ],
    },
    {
      path: 'auth-tokens/',
      name: t('Organization Tokens'),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/organizationAuthTokens')),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Organization Tokens'),
              to: '/settings/:orgId/auth-tokens/',
            },
          },
          children: [
            {
              path: 'new-token/',
              name: t('Create New Organization Token'),
              component: make(
                () => import('sentry/views/settings/organizationAuthTokens/newAuthToken')
              ),
            },
            {
              path: ':tokenId/',
              name: t('Edit Organization Token'),
              component: make(
                () =>
                  import('sentry/views/settings/organizationAuthTokens/authTokenDetails')
              ),
            },
          ],
        },
      ],
    },
    {
      path: 'early-features/',
      name: t('Early Features'),
      component: make(() => import('sentry/views/settings/earlyFeatures')),
    },
    {
      path: 'mcp-cli/',
      name: t('MCP & CLI'),
      component: make(() => import('sentry/views/settings/organizationMcpCli')),
    },
    {
      path: 'feature-flags/',
      name: t('Feature Flags'),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/settings/featureFlags')),
        },
        {
          handle: {
            settingsBreadcrumb: {
              type: 'link',
              label: t('Feature Flags'),
              to: '/settings/:orgId/feature-flags/',
            },
          },
          path: 'change-tracking/',
          name: t('Change Tracking'),
          children: [
            {
              index: true,
              component: make(
                () => import('sentry/views/settings/featureFlags/changeTracking')
              ),
            },
            {
              handle: {
                settingsBreadcrumb: {
                  type: 'link',
                  label: t('Change Tracking'),
                  to: '/settings/:orgId/feature-flags/change-tracking/',
                },
              },
              path: 'new-provider/',
              name: t('Add New Provider'),
              component: make(
                () =>
                  import('sentry/views/settings/featureFlags/changeTracking/organizationFeatureFlagsNewSecret')
              ),
            },
          ],
        },
      ],
    },
    {path: 'stats/', name: t('Stats'), children: statsChildren},
    {
      path: 'data-forwarding/',
      name: t('Data Forwarding'),
      children: [
        {
          index: true,
          component: make(
            () => import('sentry/views/settings/organizationDataForwarding')
          ),
        },
        {
          path: 'setup/',
          component: make(
            () => import('sentry/views/settings/organizationDataForwarding/setup')
          ),
        },
        {
          path: ':dataForwarderId/edit/',
          component: make(
            () => import('sentry/views/settings/organizationDataForwarding/edit')
          ),
        },
      ],
    },
    {
      path: 'console-sdk-invites/',
      name: t('Console SDK Invites'),
      component: make(
        () => import('sentry/views/settings/organizationConsoleSdkInvites')
      ),
    },
  ];
  const orgSettingsRoutes: SentryRouteObject = {
    component: make(
      () => import('sentry/views/settings/organization/organizationSettingsLayout')
    ),
    children: orgSettingsChildren,
  };

  const subscriptionSettingsRoutes = routeHook('routes:subscription-settings');

  const legacySettingsRedirects: SentryRouteObject = {
    children: [
      {
        path: ':projectId/',
        redirectTo: '/settings/:orgId/projects/:projectId/',
        handle: {customerDomainRedirectTo: '/settings/projects/:projectId/'},
      },
      {
        path: ':projectId/alerts/',
        redirectTo: '/settings/:orgId/projects/:projectId/alerts/',
        handle: {customerDomainRedirectTo: '/settings/projects/:projectId/alerts/'},
      },
      {
        path: ':projectId/alerts/rules/',
        redirectTo: '/settings/:orgId/projects/:projectId/alerts/rules/',
        handle: {customerDomainRedirectTo: '/settings/projects/:projectId/alerts/rules/'},
      },
      {
        path: ':projectId/alerts/rules/:ruleId/',
        redirectTo: '/settings/:orgId/projects/:projectId/alerts/rules/:ruleId/',
        handle: {
          customerDomainRedirectTo: '/settings/projects/:projectId/alerts/rules/:ruleId/',
        },
      },
    ],
  };

  const settingsRoutes: SentryRouteObject = {
    handle: {settingsBreadcrumb: {type: 'link', label: t('Settings'), to: '/settings/'}},
    path: '/settings/',
    name: t('Settings'),
    component: SettingsWrapper,
    children: [
      {index: true, component: make(() => import('sentry/views/settings/settingsIndex'))},
      accountSettingsRoutes,
      {
        component: withDomainRequired(NoOp),
        customerDomainOnlyRoute: true,
        children: [orgSettingsRoutes, projectSettingsRoutes, subscriptionSettingsRoutes],
      },
      {
        path: ':orgId/',
        component: withDomainRedirect(NoOp),
        children: [
          orgSettingsRoutes,
          projectSettingsRoutes,
          subscriptionSettingsRoutes,
          legacySettingsRedirects,
        ],
      },
    ],
  };

  return {org: [settingsRoutes]};
}
