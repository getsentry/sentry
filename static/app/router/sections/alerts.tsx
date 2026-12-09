import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {withDomainRedirect} from 'sentry/utils/withDomainRedirect';
import {withDomainRequired} from 'sentry/utils/withDomainRequired';
import {automationRoutes} from 'sentry/views/automations/routes';
import {detectorRoutes} from 'sentry/views/detectors/routes';

export const alertChildRoutes = (forCustomerDomain: boolean): SentryRouteObject[] => [
  {
    index: true,
    redirectTo: forCustomerDomain ? '/monitors/' : '/organizations/:orgId/monitors/',
  },
  {
    path: 'rules/',
    children: [
      {
        // Kept as a redirect: the MS Teams installation card links here, and
        // Adaptive Card buttons cannot be rewritten once delivered.
        index: true,
        component: make(
          () =>
            import('sentry/views/alerts/workflowEngineRedirectWrappers/alertRulesListRedirect')
        ),
      },
      {
        path: 'details/:ruleId/',
        component: make(
          () =>
            import('sentry/views/alerts/workflowEngineRedirectWrappers/metricAlertRuleDetails')
        ),
      },
      {
        path: ':projectId/',
        component: make(() => import('sentry/views/alerts/builder/projectProvider')),
        children: [
          {
            index: true,
            redirectTo: forCustomerDomain
              ? '/monitors/'
              : '/organizations/:orgId/monitors/',
          },
          {
            path: ':ruleId/',
            component: make(
              () =>
                import('sentry/views/alerts/workflowEngineRedirectWrappers/issueAlertRuleEditRedirect')
            ),
          },
        ],
      },
      {
        path: ':projectId/:ruleId/details/',
        component: make(
          () =>
            import('sentry/views/alerts/workflowEngineRedirectWrappers/issueAlertRuleDetails')
        ),
      },
      {
        path: 'uptime/',
        component: make(() => import('sentry/views/detectors/components/uptime')),
        children: [
          {
            path: ':projectId/:detectorId/details/',
            component: make(
              () =>
                import('sentry/views/alerts/workflowEngineRedirectWrappers/uptimeAlertRuleDetails')
            ),
          },
          {
            path: 'existing-or-create/',
            component: make(
              () =>
                import('sentry/views/alerts/workflowEngineRedirectWrappers/uptimeExistingOrCreate')
            ),
          },
        ],
      },
      {
        path: 'crons/',
        component: make(() => import('sentry/views/alerts/rules/crons')),
        children: [
          {
            path: ':projectId/:monitorSlug/details/',
            component: make(() => import('sentry/views/alerts/rules/crons/details')),
          },
        ],
      },
    ],
  },
  {
    path: 'metric-rules/',
    children: [
      {
        index: true,
        redirectTo: forCustomerDomain ? '/monitors/' : '/organizations/:orgId/monitors/',
      },
      {
        path: ':projectId/',
        component: make(() => import('sentry/views/alerts/builder/projectProvider')),
        children: [
          {
            index: true,
            redirectTo: forCustomerDomain
              ? '/monitors/'
              : '/organizations/:orgId/monitors/',
          },
          {
            path: ':ruleId/',
            component: make(
              () =>
                import('sentry/views/alerts/workflowEngineRedirectWrappers/metricAlertRuleEditRedirect')
            ),
          },
        ],
      },
    ],
  },
  {
    path: 'uptime-rules/',
    children: [
      {
        path: ':projectId/',
        component: make(() => import('sentry/views/alerts/builder/projectProvider')),
        children: [
          {
            path: ':ruleId/',
            component: make(
              () =>
                import('sentry/views/alerts/workflowEngineRedirectWrappers/metricAlertRuleEdit')
            ),
          },
        ],
      },
    ],
  },
  {
    path: 'crons-rules/',
    children: [
      {
        path: ':projectId/',
        component: make(() => import('sentry/views/alerts/builder/projectProvider')),
        children: [
          {
            path: ':monitorSlug/',
            component: make(() => import('sentry/views/alerts/edit')),
          },
        ],
      },
    ],
  },
  {
    path: 'wizard/',
    component: make(
      () =>
        import('sentry/views/alerts/workflowEngineRedirectWrappers/monitorCreateRedirect')
    ),
  },
  {
    path: 'new/',
    children: [
      {
        index: true,
        redirectTo: forCustomerDomain
          ? '/alerts/wizard/'
          : '/organizations/:orgId/alerts/wizard/',
      },
      {
        path: ':alertType/',
        component: make(
          () =>
            import('sentry/views/alerts/workflowEngineRedirectWrappers/monitorCreateRedirect')
        ),
      },
    ],
  },
  {
    path: ':alertId/',
    component: make(
      () => import('sentry/views/alerts/workflowEngineRedirectWrappers/incident')
    ),
  },
  {
    path: ':projectId/new/',
    component: make(
      () =>
        import('sentry/views/alerts/workflowEngineRedirectWrappers/monitorCreateRedirect')
    ),
  },
  {
    path: ':projectId/wizard/',
    component: make(
      () =>
        import('sentry/views/alerts/workflowEngineRedirectWrappers/monitorCreateRedirect')
    ),
  },
];

export function routes(): SectionRoutes {
  const alertRoutes: SentryRouteObject = {
    children: [
      {
        path: '/alerts/',
        component: withDomainRequired(make(() => import('sentry/views/alerts'))),
        customerDomainOnlyRoute: true,
        children: alertChildRoutes(true),
      },
      {
        path: '/organizations/:orgId/alerts/',
        component: withDomainRedirect(make(() => import('sentry/views/alerts'))),
        children: alertChildRoutes(false),
      },
    ],
  };

  const monitorRoutes: SentryRouteObject = {
    path: '/monitors/',
    withOrgPath: true,
    component: make(() => import('sentry/views/detectors/detectorViewContainer')),
    children: [
      ...detectorRoutes.children!,
      automationRoutes,
      {
        path: 'my-monitors/',
        component: make(() => import('sentry/views/detectors/list/myMonitors')),
      },
      {
        path: 'errors/',
        component: make(() => import('sentry/views/detectors/list/error')),
      },
      {
        path: 'metrics/',
        component: make(() => import('sentry/views/detectors/list/metric')),
      },
      {path: 'crons/', component: make(() => import('sentry/views/detectors/list/cron'))},
      {
        path: 'uptime/',
        component: make(() => import('sentry/views/detectors/list/uptime')),
      },
      {
        path: 'mobile-builds/',
        component: make(() => import('sentry/views/detectors/list/mobileBuild')),
      },
    ],
  };

  return {org: [alertRoutes, monitorRoutes]};
}
