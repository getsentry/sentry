import type {Location, LocationDescriptor} from 'history';
import {LocationFixture} from 'sentry-fixture/locationFixture';

/**
 * Vendored from react-router v3 for the legacy router fixtures.
 */
export interface PlainRoute<Props = any> {
  childRoutes?: PlainRoute[] | undefined;
  children?: React.ReactNode;
  component?: React.ComponentType<any> | undefined;
  indexRoute?: PlainRoute | undefined;
  path?: string | undefined;
  props?: Props | undefined;
}

export interface InjectedRouter<P = Record<string, string | undefined>, Q = any> {
  go: (n: number) => void;
  goBack: () => void;
  goForward: () => void;
  isActive: (location: LocationDescriptor, indexOnly?: boolean) => boolean;
  location: Location<Q>;
  params: P;
  push: (location: LocationDescriptor) => void;
  replace: (location: LocationDescriptor) => void;
  routes: PlainRoute[];
}

/**
 * @deprecated Use `initialRouterConfig` and the real react-router instead.
 * https://develop.sentry.dev/frontend/using-rtl/#testing-route-changes
 */
export function RouterFixture(params = {}): InjectedRouter {
  return {
    push: jest.fn(),
    replace: jest.fn(),
    go: jest.fn(),
    goBack: jest.fn(),
    goForward: jest.fn(),
    isActive: jest.fn(),
    location: LocationFixture(),
    routes: [],
    params: {},
    ...params,
  };
}
