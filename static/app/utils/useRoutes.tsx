import {useMemo} from 'react';
import {useMatches} from 'react-router';

import type {PlainRoute} from 'sentry/types/legacyReactRouter';

/**
 * @deprecated Please do not use this. Switch to useMatches() from 'react-router'
 *
 * See https://github.com/getsentry/frontend-tsc/issues/78
 */
export function useRoutes(): PlainRoute[] {
  const matches = useMatches();

  // XXX(epurkhiser): This transforms native React Router matches back to old
  // style react-router 3 route matches.
  //
  return useMemo(
    () =>
      matches.map<PlainRoute>(match => {
        // We put things like `name` (for breadcrumbs) in the handle. Extract
        // it out here
        const extra = match.handle as {path?: string} | undefined;

        // React Router matches return a `pathname`, but the route is
        // resolved, so it does not include the parameter slug (like
        // `:issueId`) and has the prefixing route, so if the route part is
        // just `:issueId`, but is nested under `/issues/` it will be
        // `/issues/:issueId`, which is not what react-router 3 did.
        //
        // To shim for this, we are storing the unresolved `path` of the route
        // in the user-data `handle` object, so we can just extract it from
        // there
        const path: string = extra?.path ?? '';

        return {path, ...extra};
      }, []),
    [matches]
  );
}
