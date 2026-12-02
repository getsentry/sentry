import {generatePath, useMatches, type Params} from 'react-router';
import trimEnd from 'lodash/trimEnd';

import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';

export function useMatchedRoute() {
  const matches = useMatches();
  return {
    pattern: getRouteStringFromRoutes({matches, useRegisteredPath: true}),
    params: matches.at(-1)?.params ?? {},
  };
}

export function generateMatchedPath(pattern: string, params: Params): string {
  const splat = params['*'];
  // React Router interpolates splats verbatim, including decoded URL delimiters.
  const encodedParams =
    splat === undefined
      ? params
      : {...params, '*': splat.split('/').map(encodeURIComponent).join('/')};

  return `${trimEnd(generatePath(pattern, encodedParams), '/')}/`;
}
