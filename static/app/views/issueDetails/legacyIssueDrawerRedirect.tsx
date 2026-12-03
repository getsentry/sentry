import {useEffect} from 'react';
import {Navigate, useLocation, useMatches, useParams} from 'react-router';
import * as Sentry from '@sentry/react';

import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';
import {useLastKnownRoute} from 'sentry/views/lastKnownRouteContextProvider';

import {IssueDrawer} from './types';

/**
 * Issue details drawers used to be routes such as `/issues/:groupId/activity/`.
 * Redirect those to the same page with the `drawer` query param, keeping the
 * rest of the query.
 */
function LegacyIssueDrawerRedirect({drawer}: {drawer: IssueDrawer}) {
  const location = useLocation();
  const {tagKey} = useParams<{tagKey?: string}>();
  const lastKnownRoute = useLastKnownRoute();
  const route = getRouteStringFromRoutes({matches: useMatches()});

  // Links in the app should use the `drawer` query param. This shows which
  // routes still get legacy links, and where they come from.
  useEffect(() => {
    Sentry.logger.info('Legacy issue drawer route redirected', {
      drawer,
      last_known_route: lastKnownRoute,
      route,
    });
  }, [drawer, lastKnownRoute, route]);

  // Drop the drawer segment, plus the tag key segment when there is one.
  const segments = location.pathname.split('/').filter(Boolean);
  const pathname = `/${segments.slice(0, tagKey ? -2 : -1).join('/')}/`;

  const search = new URLSearchParams(location.search);
  search.set('drawer', drawer);
  if (tagKey) {
    search.set('tagKey', tagKey);
  }

  return (
    <Navigate
      replace
      to={{pathname, search: `?${search.toString()}`, hash: location.hash}}
    />
  );
}

export function LegacyActivityDrawerRedirect() {
  return <LegacyIssueDrawerRedirect drawer={IssueDrawer.ACTIVITY} />;
}

export function LegacyDistributionsDrawerRedirect() {
  return <LegacyIssueDrawerRedirect drawer={IssueDrawer.DISTRIBUTIONS} />;
}

export function LegacyMergedDrawerRedirect() {
  return <LegacyIssueDrawerRedirect drawer={IssueDrawer.MERGED} />;
}

export function LegacySimilarIssuesDrawerRedirect() {
  return <LegacyIssueDrawerRedirect drawer={IssueDrawer.SIMILAR_ISSUES} />;
}
