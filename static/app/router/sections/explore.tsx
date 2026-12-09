import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import {
  CONVERSATIONS_DETAIL_SUB_PATH,
  EXPLORE_AGENTS_SUB_PATH,
} from 'sentry/views/explore/conversations/settings';

import {makeTraceView, makeTransactionSummaryRoute} from './shared';

export function routes(): SectionRoutes {
  const traceView = makeTraceView();
  const transactionSummaryRoute = makeTransactionSummaryRoute(traceView);
  const replayChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/explore/replays/list'))},
    {path: 'selectors/', redirectTo: '/replays/'},
    {
      path: ':replaySlug/',
      component: make(() => import('sentry/views/explore/replays/details')),
    },
  ];
  const replayRoutes: SentryRouteObject = {
    path: '/replays/',
    component: make(() => import('sentry/views/explore/replays/index')),
    withOrgPath: true,
    children: replayChildren,
  };

  const releaseChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/explore/releases/list'))},
    {
      path: ':release/',
      component: make(() => import('sentry/views/explore/releases/detail')),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/explore/releases/detail/overview')),
        },
        {
          path: 'commits/',
          component: make(
            () => import('sentry/views/explore/releases/detail/commitsAndFiles/commits')
          ),
        },
        {
          path: 'files-changed/',
          component: make(
            () =>
              import('sentry/views/explore/releases/detail/commitsAndFiles/filesChanged')
          ),
        },
        {
          path: 'builds/',
          component: make(
            () =>
              import('sentry/views/explore/releases/detail/commitsAndFiles/preprodBuilds')
          ),
        },
      ],
    },
  ];
  const releasesRoutes: SentryRouteObject = {
    children: [
      {
        path: '/releases/',
        component: make(() => import('sentry/views/explore/releases/index')),
        withOrgPath: true,
        children: releaseChildren,
      },
      {
        path: '/releases/new-events/',
        redirectTo: '/organizations/:orgId/releases/:release/',
      },
      {
        path: '/releases/all-events/',
        redirectTo: '/organizations/:orgId/releases/:release/',
      },
    ],
  };

  const snapshotsRedirect: SentryRouteObject = {
    children: [
      {path: '/snapshots/', redirectTo: '/explore/releases/?tab=snapshots'},
      {
        path: '/organizations/:orgId/snapshots/',
        redirectTo: '/organizations/:orgId/explore/releases/?tab=snapshots',
      },
    ],
  };

  const discoverErrorsChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/discover/homepage'))},
    {path: 'homepage/', component: make(() => import('sentry/views/discover/homepage'))},
    traceView,
    {path: 'queries/', component: make(() => import('sentry/views/discover/landing'))},
    {path: 'results/', component: make(() => import('sentry/views/discover/results'))},
    {
      path: ':eventSlug/',
      component: make(() => import('sentry/views/discover/eventDetails')),
    },
  ];
  const discoverErrorsRoutes: SentryRouteObject = {
    path: '/discover/',
    component: make(() => import('sentry/views/discover')),
    withOrgPath: true,
    children: discoverErrorsChildren,
  };

  const errorsChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/explore/errors/content'))},
  ];
  const errorsRoutes: SentryRouteObject = {
    path: '/errors-v2/',
    component: make(() => import('sentry/views/explore/errors')),
    withOrgPath: true,
    children: errorsChildren,
  };

  // Redirects for old LLM monitoring routes

  const tracesChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/traces/content'))},
    traceView,
    {
      path: 'compare/',
      component: make(() => import('sentry/views/explore/multiQueryMode')),
    },
  ];
  const tracesRoutes: SentryRouteObject = {
    path: '/traces/',
    component: make(() => import('sentry/views/traces')),
    withOrgPath: true,
    children: tracesChildren,
  };

  const logsChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/explore/logs/content'))},
    traceView,
  ];

  const metricsChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/explore/metrics/content'))},
    traceView,
  ];

  const profilingChildren: SentryRouteObject[] = [
    {
      index: true,
      component: make(() => import('sentry/views/explore/profiling/content')),
    },
    {
      path: 'summary/:projectId/',
      component: make(
        () => import('sentry/views/explore/profiling/profileSummaryRedirect')
      ),
    },
    traceView,
    {
      path: 'profile/:projectId/',
      component: make(
        () => import('sentry/views/explore/profiling/continuousProfileProvider')
      ),
      children: [
        {
          path: 'flamegraph/',
          component: make(
            () => import('sentry/views/explore/profiling/continuousProfileFlamegraph')
          ),
        },
      ],
    },
    {
      path: 'profile/:projectId/:eventId/',
      component: make(
        () => import('sentry/views/explore/profiling/transactionProfileProvider')
      ),
      children: [
        {
          path: 'flamegraph/',
          component: make(
            () => import('sentry/views/explore/profiling/profileFlamechart')
          ),
        },
      ],
    },
  ];
  const profilingRoutes: SentryRouteObject = {
    path: '/profiling/',
    component: make(() => import('sentry/views/explore/profiling')),
    withOrgPath: true,
    children: profilingChildren,
  };

  const exploreChildren: SentryRouteObject[] = [
    {index: true, component: make(() => import('sentry/views/explore/indexRedirect'))},
    {
      path: 'profiles/',
      component: make(() => import('sentry/views/explore/profiling')),
      children: profilingChildren,
    },
    {
      path: 'profiling/*',
      component: make(() => import('sentry/views/explore/profiling/profilingRedirect')),
    },
    {
      path: 'traces/',
      component: make(() => import('sentry/views/traces')),
      children: tracesChildren,
    },
    {
      path: 'replays/',
      component: make(() => import('sentry/views/explore/replays/index')),
      children: replayChildren,
    },
    {
      path: 'errors/',
      component: make(() => import('sentry/views/discover')),
      children: discoverErrorsChildren,
    },
    {
      path: 'discover/',
      component: make(() => import('sentry/views/discover')),
      children: discoverErrorsChildren,
    },
    {
      path: 'releases/',
      component: make(() => import('sentry/views/explore/releases/index')),
      children: releaseChildren,
    },
    {
      path: 'logs/',
      component: make(() => import('sentry/views/explore/logs')),
      children: logsChildren,
    },
    {
      path: 'metrics/',
      component: make(() => import('sentry/views/explore/metrics')),
      children: metricsChildren,
    },
    {
      path: `${EXPLORE_AGENTS_SUB_PATH}/`,
      component: make(() => import('sentry/views/explore/conversations/layout')),
      children: [
        {
          index: true,
          component: make(() => import('sentry/views/explore/conversations/overview')),
        },
        {
          path: `${CONVERSATIONS_DETAIL_SUB_PATH}/:conversationId/`,
          component: make(
            () => import('sentry/views/explore/conversations/conversationDetail')
          ),
        },
        transactionSummaryRoute,
        traceView,
      ],
    },
    {
      // Redirect the legacy `/explore/conversations/*` paths to `/explore/agents/`.
      path: 'conversations/',
      children: [
        {
          index: true,
          component: make(
            () => import('sentry/views/explore/conversations/conversationsRedirect')
          ),
        },
        {
          path: ':conversationId/',
          component: make(
            () => import('sentry/views/explore/conversations/conversationsRedirect')
          ),
        },
      ],
    },
    {
      path: 'errors-v2/',
      component: make(() => import('sentry/views/explore/errors')),
      children: errorsChildren,
    },
    {
      path: 'saved-queries/',
      component: make(() => import('sentry/views/explore/savedQueries')),
    },
    {
      path: 'saved-formulas/',
      component: make(() => import('sentry/views/explore/savedFormulas')),
    },
    {
      path: 'saved-formulas/new/',
      component: make(() => import('sentry/views/explore/savedFormulas/formulaBuilder')),
    },
    {
      path: 'saved-formulas/:formulaId/',
      component: make(() => import('sentry/views/explore/savedFormulas/formulaBuilder')),
    },
    // Unknown /explore/ subpaths redirect to the default explore view, rather
    // than falling through to the `/:orgId/:projectId/` legacy redirect and
    // rendering "The project you were looking for was not found".
    //
    // Real routes outrank these on specificity, so they win regardless of
    // where they sit in this array. Keep these last anyway: order is the
    // tiebreaker if a sibling ever scores the same.
    {
      path: ':catchAll/',
      component: make(() => import('sentry/views/explore/indexRedirect')),
    },
    {
      // Same, for deeper paths. Not `:catchAll/*` — our SDK matches relative
      // route paths against the full pathname, so that pattern would rename
      // every transaction in the app to `/:catchAll/...`.
      path: '*',
      component: make(() => import('sentry/views/explore/indexRedirect')),
    },
  ];
  const exploreRoutes: SentryRouteObject = {
    path: '/explore/',
    withOrgPath: true,
    children: exploreChildren,
  };

  return {
    org: [
      replayRoutes,
      releasesRoutes,
      snapshotsRedirect,
      discoverErrorsRoutes,
      errorsRoutes,
      tracesRoutes,
      exploreRoutes,
      profilingRoutes,
    ],
  };
}
