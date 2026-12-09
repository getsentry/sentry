import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {MODULE_BASE_URLS} from 'sentry/views/insights/common/utils/useModuleURL';
import {AGENTS_LANDING_SUB_PATH} from 'sentry/views/insights/pages/agents/settings';
import {BACKEND_LANDING_SUB_PATH} from 'sentry/views/insights/pages/backend/settings';
import {FRONTEND_LANDING_SUB_PATH} from 'sentry/views/insights/pages/frontend/settings';
import {MCP_LANDING_SUB_PATH} from 'sentry/views/insights/pages/mcp/settings';
import {MOBILE_LANDING_SUB_PATH} from 'sentry/views/insights/pages/mobile/settings';
import {DOMAIN_VIEW_BASE_URL} from 'sentry/views/insights/pages/settings';
import {getModuleView} from 'sentry/views/insights/pages/utils';
import {INSIGHTS_BASE_URL} from 'sentry/views/insights/settings';
import {ModuleName} from 'sentry/views/insights/types';

import {makeProjectsChildren} from './projects';
import {makeTraceView, makeTransactionSummaryRoute} from './shared';

export function routes(): SectionRoutes {
  const traceView = makeTraceView();
  const transactionSummaryRoute = makeTransactionSummaryRoute(traceView);
  const projectsChildren = makeProjectsChildren();
  const llmMonitoringRedirects: SentryRouteObject = {
    children: [
      {
        path: '/llm-monitoring/',
        redirectTo: `/${INSIGHTS_BASE_URL}/${AGENTS_LANDING_SUB_PATH}/`,
        customerDomainOnlyRoute: true,
      },
      {
        path: '/organizations/:orgId/llm-monitoring/',
        redirectTo: `/organizations/:orgId/${INSIGHTS_BASE_URL}/${AGENTS_LANDING_SUB_PATH}/`,
      },
    ],
  };

  const moduleUrlToModule = Object.fromEntries(
    Object.values(ModuleName).map(name => [MODULE_BASE_URLS[name], name])
  );

  const insightsRedirectObjects: SentryRouteObject[] = Object.values(MODULE_BASE_URLS)
    .map(moduleBaseURL =>
      moduleBaseURL
        ? {
            path: `${moduleBaseURL}/*`,
            redirectTo: `/${DOMAIN_VIEW_BASE_URL}/${getModuleView(
              moduleUrlToModule[moduleBaseURL]!
            )}/${moduleBaseURL}/`,
          }
        : null
    )
    .filter(route => route !== null);

  const moduleRoutes: SentryRouteObject[] = [
    {
      path: `${MODULE_BASE_URLS[ModuleName.HTTP]}/`,
      children: [
        {
          index: true,
          handle: {module: ModuleName.HTTP},
          component: make(
            () => import('sentry/views/insights/http/views/httpLandingPage')
          ),
        },
        {
          path: 'domains/',
          component: make(
            () => import('sentry/views/insights/http/views/httpDomainSummaryPage')
          ),
        },
      ],
    },
    {
      path: `${MODULE_BASE_URLS[ModuleName.VITAL]}/`,
      children: [
        {
          index: true,
          handle: {module: ModuleName.VITAL},
          component: make(
            () =>
              import('sentry/views/insights/browser/webVitals/views/webVitalsLandingPage')
          ),
        },
        {
          path: 'overview/',
          component: make(
            () => import('sentry/views/insights/browser/webVitals/views/pageOverview')
          ),
        },
      ],
    },
    {
      path: `${MODULE_BASE_URLS[ModuleName.RESOURCE]}/`,
      children: [
        {
          index: true,
          handle: {module: ModuleName.RESOURCE},
          component: make(
            () =>
              import('sentry/views/insights/browser/resources/views/resourcesLandingPage')
          ),
        },
        {
          path: 'spans/span/:groupId/',
          component: make(
            () =>
              import('sentry/views/insights/browser/resources/views/resourceSummaryPage')
          ),
        },
      ],
    },
    {
      path: `${MODULE_BASE_URLS[ModuleName.DB]}/`,
      children: [
        {
          index: true,
          handle: {module: ModuleName.DB},
          component: make(
            () => import('sentry/views/insights/database/views/databaseLandingPage')
          ),
        },
        {
          path: 'spans/span/:groupId/',
          component: make(
            () => import('sentry/views/insights/database/views/databaseSpanSummaryPage')
          ),
        },
      ],
    },
    {
      path: `${MODULE_BASE_URLS[ModuleName.CACHE]}/`,
      children: [
        {
          index: true,
          handle: {module: ModuleName.CACHE},
          component: make(
            () => import('sentry/views/insights/cache/views/cacheLandingPage')
          ),
        },
      ],
    },
    {
      path: `${MODULE_BASE_URLS[ModuleName.QUEUE]}/`,
      children: [
        {
          index: true,
          handle: {module: ModuleName.QUEUE},
          component: make(
            () => import('sentry/views/insights/queues/views/queuesLandingPage')
          ),
        },
        {
          path: 'destination/',
          component: make(
            () => import('sentry/views/insights/queues/views/destinationSummaryPage')
          ),
        },
      ],
    },
    {
      path: `${MODULE_BASE_URLS[ModuleName.MOBILE_VITALS]}/`,
      children: [
        {
          index: true,
          handle: {module: ModuleName.MOBILE_VITALS},
          component: make(
            () => import('sentry/views/insights/mobile/screens/views/screensLandingPage')
          ),
        },
        {
          path: 'details/',
          component: make(
            () => import('sentry/views/insights/mobile/screens/views/screenDetailsPage')
          ),
        },
      ],
    },
    {
      path: `${MODULE_BASE_URLS[ModuleName.SESSIONS]}/`,
      children: [
        {
          handle: {module: ModuleName.SESSIONS},
          index: true,
          component: make(() => import('sentry/views/insights/sessions/views/overview')),
        },
      ],
    },
  ];

  const domainViewChildRoutes: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/insights/index'))},
    transactionSummaryRoute,
    {
      path: `${FRONTEND_LANDING_SUB_PATH}/`,
      component: make(() => import('sentry/views/insights/pages/frontend/layout')),
      children: [
        {
          index: true,
          handle: {module: undefined},
          component: make(
            () => import('sentry/views/insights/pages/frontend/frontendOverviewPage')
          ),
        },
        transactionSummaryRoute,
        traceView,
        ...moduleRoutes,
      ],
    },
    {
      path: `${BACKEND_LANDING_SUB_PATH}/`,
      component: make(() => import('sentry/views/insights/pages/backend/layout')),
      children: [
        {
          index: true,
          handle: {module: undefined},
          component: make(
            () => import('sentry/views/insights/pages/backend/backendOverviewPage')
          ),
        },
        transactionSummaryRoute,
        traceView,
        ...moduleRoutes,
      ],
    },
    {
      path: `${MOBILE_LANDING_SUB_PATH}/`,
      component: make(() => import('sentry/views/insights/pages/mobile/layout')),
      children: [
        {
          index: true,
          handle: {module: undefined},
          component: make(
            () => import('sentry/views/insights/pages/mobile/mobileOverviewPage')
          ),
        },
        transactionSummaryRoute,
        traceView,
        ...moduleRoutes,
      ],
    },
    // Redirect old links to the new mcp landing page
    {path: 'ai/mcp/', redirectTo: `/${DOMAIN_VIEW_BASE_URL}/${MCP_LANDING_SUB_PATH}/`},
    {
      path: `${MCP_LANDING_SUB_PATH}/`,
      component: make(() => import('sentry/views/insights/pages/mcp/layout')),
      children: [
        {
          index: true,
          handle: {module: undefined},
          component: make(() => import('sentry/views/insights/pages/mcp/overview')),
        },
        transactionSummaryRoute,
        traceView,
        {
          path: `${MODULE_BASE_URLS[ModuleName.MCP_TOOLS]}/`,
          children: [
            {
              index: true,
              handle: {module: ModuleName.MCP_TOOLS},
              component: make(
                () => import('sentry/views/insights/mcp-tools/views/mcpToolsLandingPage')
              ),
            },
          ],
        },
        {
          path: `${MODULE_BASE_URLS[ModuleName.MCP_RESOURCES]}/`,
          children: [
            {
              index: true,
              handle: {module: ModuleName.MCP_RESOURCES},
              component: make(
                () =>
                  import('sentry/views/insights/mcp-resources/views/mcpResourcesLandingPage')
              ),
            },
          ],
        },
        {
          path: `${MODULE_BASE_URLS[ModuleName.MCP_PROMPTS]}/`,
          children: [
            {
              index: true,
              handle: {module: ModuleName.MCP_PROMPTS},
              component: make(
                () =>
                  import('sentry/views/insights/mcp-prompts/views/mcpPromptsLandingPage')
              ),
            },
          ],
        },
      ],
    },
    // Redirect old links to the new agents landing page
    {path: 'ai/*', redirectTo: `/${DOMAIN_VIEW_BASE_URL}/${AGENTS_LANDING_SUB_PATH}/`},
    {
      path: `${AGENTS_LANDING_SUB_PATH}/`,
      component: make(() => import('sentry/views/insights/pages/agents/layout')),
      children: [
        {
          index: true,
          handle: {module: undefined},
          component: make(() => import('sentry/views/insights/pages/agents/overview')),
        },
        transactionSummaryRoute,
        traceView,
        {
          path: `${MODULE_BASE_URLS[ModuleName.AGENT_MODELS]}/`,
          children: [
            {
              index: true,
              handle: {module: ModuleName.AGENT_MODELS},
              component: make(
                () => import('sentry/views/insights/agentModels/views/modelsLandingPage')
              ),
            },
          ],
        },
        {
          path: `${MODULE_BASE_URLS[ModuleName.AGENT_TOOLS]}/`,
          children: [
            {
              index: true,
              handle: {module: ModuleName.AGENT_TOOLS},
              component: make(
                () => import('sentry/views/insights/agentTools/views/toolsLandingPage')
              ),
            },
          ],
        },
      ],
    },
    {
      path: 'projects/',
      component: make(() => import('sentry/views/projects/')),
      children: projectsChildren,
    },
    {
      path: `${FRONTEND_LANDING_SUB_PATH}/uptime/`,
      redirectTo: '/organizations/:orgId/monitors/uptime/',
    },
    {
      path: `${BACKEND_LANDING_SUB_PATH}/uptime/`,
      redirectTo: '/organizations/:orgId/monitors/uptime/',
    },
    {
      path: `${BACKEND_LANDING_SUB_PATH}/crons/`,
      redirectTo: '/organizations/:orgId/monitors/crons/',
    },
    {path: 'uptime/', redirectTo: '/organizations/:orgId/monitors/uptime/'},
    {path: 'crons/', redirectTo: '/organizations/:orgId/monitors/crons/'},
  ];

  const domainViewRoutes: SentryRouteObject = {
    path: `/${DOMAIN_VIEW_BASE_URL}/`,
    withOrgPath: true,
    children: domainViewChildRoutes,
  };

  const performanceChildren: SentryRouteObject[] = [
    {index: true, redirectTo: '/insights/frontend/'},
    transactionSummaryRoute,
    traceView,
    ...insightsRedirectObjects,
    {
      path: 'browser/resources',
      redirectTo: `/${INSIGHTS_BASE_URL}/${MODULE_BASE_URLS[ModuleName.RESOURCE]}/`,
    },
    {
      path: 'browser/assets',
      redirectTo: `/${INSIGHTS_BASE_URL}/${MODULE_BASE_URLS[ModuleName.RESOURCE]}/`,
    },
    {
      path: 'browser/pageloads',
      redirectTo: `/${INSIGHTS_BASE_URL}/${MODULE_BASE_URLS[ModuleName.VITAL]}/`,
    },
  ];
  const performanceRoutes: SentryRouteObject = {
    path: '/performance/',
    component: make(() => import('sentry/views/performance')),
    withOrgPath: true,
    children: performanceChildren,
  };

  return {org: [performanceRoutes, domainViewRoutes, llmMonitoringRedirects]};
}
