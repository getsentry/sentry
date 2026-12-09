import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import type {SentryRouteObject} from 'sentry/router/types';
import {Tab as TransactionSummaryTab} from 'sentry/views/performance/transactionSummary/tabs';

export const ProjectEventRedirect = make(() =>
  import('sentry/views/projectEventRedirect').then(m => ({
    default: m.ProjectEventRedirect,
  }))
);

export function makeTraceView(): SentryRouteObject {
  const traceView: SentryRouteObject = {
    path: 'trace/:traceSlug/',
    component: make(() => import('sentry/views/performance/traceDetails/index')),
  };

  return traceView;
}

export function makeTransactionSummaryRoute(
  traceView: SentryRouteObject
): SentryRouteObject {
  const transactionSummaryRoute: SentryRouteObject = {
    path: 'summary/',
    children: [
      traceView,
      {
        component: make(
          () => import('sentry/views/performance/transactionSummary/layout')
        ),
        children: [
          {
            index: true,
            handle: {tab: TransactionSummaryTab.TRANSACTION_SUMMARY},
            component: make(
              () =>
                import('sentry/views/performance/transactionSummary/transactionOverview')
            ),
          },
          {
            path: 'replays/',
            handle: {tab: TransactionSummaryTab.REPLAYS},
            component: make(
              () =>
                import('sentry/views/performance/transactionSummary/transactionReplays')
            ),
          },
          {
            path: 'events/',
            handle: {tab: TransactionSummaryTab.EVENTS},
            component: make(
              () =>
                import('sentry/views/performance/transactionSummary/transactionEvents')
            ),
          },
          {
            path: 'profiles/',
            handle: {tab: TransactionSummaryTab.PROFILING},
            component: make(
              () =>
                import('sentry/views/performance/transactionSummary/transactionProfiles')
            ),
          },
        ],
      },
    ],
  };

  return transactionSummaryRoute;
}
