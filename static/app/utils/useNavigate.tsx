import {useCallback} from 'react';
import {useNavigate as useReactRouterNavigate} from 'react-router';
import type {LocationDescriptor} from 'history';

import {legacyLocationDescriptorToTo} from 'sentry/router/legacy/location';

type NavigateOptions = {preventScrollReset?: boolean; replace?: boolean; state?: any};

export interface ReactRouter3Navigate {
  (to: LocationDescriptor, options?: NavigateOptions): void;
  (delta: number): void;
}

/**
 * Adapts legacy navigation destinations for React Router.
 *
 * @deprecated Import `useNavigate` from `react-router`. Convert legacy `query`
 * destinations to a path string or a `To` object with `search`.
 */
export function useNavigate(): ReactRouter3Navigate {
  const routerNavigate = useReactRouterNavigate();

  const navigate = useCallback<ReactRouter3Navigate>(
    (to: LocationDescriptor | number, options: NavigateOptions = {}) => {
      if (typeof to === 'number') {
        return routerNavigate(to);
      }

      return routerNavigate(legacyLocationDescriptorToTo(to), options);
    },
    [routerNavigate]
  );

  return navigate;
}
