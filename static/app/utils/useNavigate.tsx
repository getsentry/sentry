import {use, useMemo} from 'react';
import {
  UNSAFE_DataRouterContext,
  useNavigate as useReactRouterNavigate,
} from 'react-router';
import type {Location, LocationDescriptor} from 'history';

import {
  legacyLocationDescriptorToTo,
  toLegacyLocation,
} from 'sentry/router/legacy/location';

type NavigateOptions = {preventScrollReset?: boolean; replace?: boolean; state?: any};

interface ReactRouter3Navigate {
  (to: LocationDescriptor, options?: NavigateOptions): void;
  (delta: number): void;
  getCurrentLocation?: () => Location;
}

/**
 * Adapts legacy navigation destinations for React Router.
 *
 * @deprecated Import `useNavigate` from `react-router`. Convert legacy `query`
 * destinations to a path string or a `To` object with `search`.
 */
export function useNavigate(): ReactRouter3Navigate {
  const routerNavigate = useReactRouterNavigate();
  const router = use(UNSAFE_DataRouterContext)?.router;

  return useMemo(() => {
    const navigate: ReactRouter3Navigate = (
      to: LocationDescriptor | number,
      options: NavigateOptions = {}
    ) => {
      if (typeof to === 'number') {
        return routerNavigate(to);
      }

      return routerNavigate(legacyLocationDescriptorToTo(to), options);
    };

    if (!router) {
      return navigate;
    }

    return Object.assign(navigate, {
      getCurrentLocation: () =>
        toLegacyLocation(router.state.navigation.location ?? router.state.location),
    });
  }, [router, routerNavigate]);
}
