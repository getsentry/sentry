import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import type {SentryRouteObject} from 'sentry/router/types';
import type {InboxRouteHandle} from 'sentry/views/inbox/types';
import {GroupEventDetailsLoading} from 'sentry/views/issueDetails/groupEventDetails/groupEventDetailsLoading';
import {
  LegacyActivityDrawerRedirect,
  LegacyDistributionsDrawerRedirect,
  LegacyMergedDrawerRedirect,
  LegacySimilarIssuesDrawerRedirect,
} from 'sentry/views/issueDetails/legacyIssueDrawerRedirect';
import {
  IssueDrawer,
  LegacyIssueDrawerPaths,
  Tab,
  TabPaths,
} from 'sentry/views/issueDetails/types';
import {IssueTaxonomy} from 'sentry/views/issueList/taxonomies';

import {alertChildRoutes} from './alerts';
import {makeTraceView} from './shared';

// Each issue feed route gets its own component so that moving between the
// feed, a view and a saved search remounts the list, as it did when each route
// had its own errorHandler wrapper. They all share one chunk.
const makeOverviewWrapper = () =>
  make(() =>
    import('sentry/views/issueList/overviewWrapper').then(m => ({
      default: m.OverviewWrapper,
    }))
  );

export function routes(): SectionRoutes {
  const traceView = makeTraceView();
  const feedbackV2Children: SentryRouteObject[] = [
    {
      index: true,
      component: make(() => import('sentry/views/feedback/feedbackListPage')),
    },
    traceView,
  ];
  const feedbackv2Routes: SentryRouteObject = {
    path: '/feedback/',
    component: make(() => import('sentry/views/feedback/index')),
    withOrgPath: true,
    children: feedbackV2Children,
  };

  const issueTabs: SentryRouteObject[] = [
    {
      index: true,
      component: make(
        () => import('sentry/views/issueDetails/groupEventDetails/groupEventDetails'),
        <GroupEventDetailsLoading />
      ),
    },
    {
      path: TabPaths[Tab.REPLAYS],
      component: make(() => import('sentry/views/issueDetails/groupReplays')),
    },
    {
      path: TabPaths[Tab.EVENTS],
      component: make(() => import('sentry/views/issueDetails/groupEvents')),
    },
    {
      path: TabPaths[Tab.OPEN_PERIODS],
      component: make(() => import('sentry/views/issueDetails/groupOpenPeriods')),
    },
    {
      path: TabPaths[Tab.UPTIME_CHECKS],
      component: make(() => import('sentry/views/issueDetails/groupUptimeChecks')),
    },
    {
      path: TabPaths[Tab.CHECK_INS],
      component: make(() => import('sentry/views/issueDetails/groupCheckIns')),
    },
    {
      path: TabPaths[Tab.AUTOFIX],
      component: make(() => import('sentry/views/issueDetails/autofix')),
    },
    {
      path: TabPaths[Tab.USER_FEEDBACK],
      component: make(() => import('sentry/views/issueDetails/groupUserFeedback')),
    },
    {
      path: TabPaths[Tab.ATTACHMENTS],
      component: make(() => import('sentry/views/issueDetails/groupEventAttachments')),
    },
  ];

  const issueChildren: SentryRouteObject[] = [
    {index: true, component: makeOverviewWrapper()},
    {
      path: `${IssueTaxonomy.ERRORS_AND_OUTAGES}/`,
      component: make(() => import('sentry/views/issueList/pages/errorsOutages')),
    },
    {
      path: `${IssueTaxonomy.BREACHED_METRICS}/`,
      component: make(() => import('sentry/views/issueList/pages/breachedMetrics')),
    },
    {
      path: `${IssueTaxonomy.WARNINGS}/`,
      component: make(() => import('sentry/views/issueList/pages/warnings')),
    },
    {
      path: `${IssueTaxonomy.SENTRY_CONFIGURATION}/`,
      component: make(() => import('sentry/views/issueList/pages/sentryConfiguration')),
    },
    {path: 'inbox/', component: make(() => import('sentry/views/issueList/pages/inbox'))},
    {
      path: 'views/',
      component: make(
        () => import('sentry/views/issueList/issueViews/issueViewsList/issueViewsList')
      ),
    },
    {
      path: 'autofix/',
      component: make(() => import('sentry/views/seerWorkflows/overview')),
    },
    {
      path: 'autofix/recent/',
      component: make(() => import('sentry/views/issueList/pages/autofix/recentlyRun')),
    },
    {path: 'autofix/runs/', component: make(() => import('sentry/views/seerRunsDemo'))},
    {
      path: 'autofix/issues/',
      component: make(() => import('sentry/views/autofixIssuesDemo')),
    },
    {path: 'autofix/overview/', redirectTo: '../autofix/'},
    {path: 'views/:viewId/', component: makeOverviewWrapper()},
    {path: 'searches/:searchId/', component: makeOverviewWrapper()},
    // Drawers used to be routes, now they are opened with the `drawer` query param.
    // `tags/` is the oldest name for the distributions drawer.
    ...[':groupId/', `:groupId/${TabPaths[Tab.EVENTS]}:eventId/`].flatMap(
      (prefix): SentryRouteObject[] => [
        {
          path: `${prefix}${LegacyIssueDrawerPaths[IssueDrawer.ACTIVITY]}`,
          component: LegacyActivityDrawerRedirect,
        },
        {
          path: `${prefix}${LegacyIssueDrawerPaths[IssueDrawer.MERGED]}`,
          component: LegacyMergedDrawerRedirect,
        },
        {
          path: `${prefix}${LegacyIssueDrawerPaths[IssueDrawer.SIMILAR_ISSUES]}`,
          component: LegacySimilarIssuesDrawerRedirect,
        },
        ...[LegacyIssueDrawerPaths[IssueDrawer.DISTRIBUTIONS], 'tags/'].flatMap(path => [
          {path: `${prefix}${path}`, component: LegacyDistributionsDrawerRedirect},
          {
            path: `${prefix}${path}:tagKey/`,
            component: LegacyDistributionsDrawerRedirect,
          },
        ]),
      ]
    ),
    {
      path: ':groupId/',
      component: make(() => import('sentry/views/issueDetails/groupDetails')),
      children: [
        ...issueTabs,
        {path: `${TabPaths[Tab.EVENTS]}:eventId/`, children: issueTabs},
      ],
    },
    {
      path: 'feedback/',
      component: make(() => import('sentry/views/feedback/index')),
      children: feedbackV2Children,
    },
    {
      path: 'alerts/',
      component: make(() => import('sentry/views/alerts')),
      children: alertChildRoutes(true),
    },
    traceView,
  ];
  const inboxRoutes: SentryRouteObject = {
    path: '/inbox/',
    withOrgPath: true,
    component: make(() => import('sentry/views/inbox')),
    children: [
      {
        index: true,
        component: make(() => import('sentry/views/inbox/inboxEmptyPreview')),
      },
      {
        path: 'issue/:id/',
        component: make(() => import('sentry/views/inbox/inboxIssuePreview')),
        handle: {inboxSubjectType: 'issue'} satisfies InboxRouteHandle,
      },
      {
        path: 'notebook/:id/',
        component: make(() => import('sentry/views/inbox/inboxNotebookPreview')),
        handle: {inboxSubjectType: 'notebook'} satisfies InboxRouteHandle,
      },
    ],
  };

  const issueRoutes: SentryRouteObject = {
    path: '/issues/',
    withOrgPath: true,
    children: issueChildren,
  };

  return {org: [feedbackv2Routes, inboxRoutes, issueRoutes]};
}
