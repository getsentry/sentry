import {use, useMemo} from 'react';
import {useNavigate as useReactRouterNavigate} from 'react-router';
import type {LocationDescriptor} from 'history';

import {legacyLocationDescriptorToTo} from 'sentry/router/legacy/location';
import {
  LocationReaderContext,
  type LocationReader,
} from 'sentry/router/locationReaderContext';

type NavigateOptions = {preventScrollReset?: boolean; replace?: boolean; state?: any};

interface ReactRouter3Navigate {
  (to: LocationDescriptor, options?: NavigateOptions): void;
  (delta: number): void;
  getCurrentLocation?: LocationReader;
}

/**
 * Adapts legacy navigation destinations for React Router.
 *
 * @deprecated Import `useNavigate` from `react-router`. Convert legacy `query`
 * destinations to a path string or a `To` object with `search`.
 */
export function useNavigate(): ReactRouter3Navigate {
  const routerNavigate = useReactRouterNavigate();
  const getCurrentLocation = use(LocationReaderContext);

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

    return Object.assign(navigate, {getCurrentLocation});
  }, [getCurrentLocation, routerNavigate]);
}
