import {useMatches} from 'react-router';

import {getRouteStringFromRoutes} from 'sentry/utils/getRouteStringFromRoutes';

export function useMatchedRoute() {
  const matches = useMatches();
  return {
    pattern: getRouteStringFromRoutes({matches, useRegisteredPath: true}),
    params: matches.at(-1)?.params ?? {},
  };
}
