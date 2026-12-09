import {createContext, useContext} from 'react';
import type {RouteObject} from 'react-router';

const RouteConfigContext = createContext<RouteObject[] | null>(null);

export const RouteConfigProvider = RouteConfigContext.Provider;

/**
 * The routes the router has loaded so far. Route sections the user has not
 * visited yet are missing.
 */
export function useRouteConfig() {
  return useContext(RouteConfigContext);
}
