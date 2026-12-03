import type {Location, LocationDescriptor} from 'history';
import {LocationFixture} from 'sentry-fixture/locationFixture';

import type {PlainRoute} from 'sentry/types/legacyReactRouter';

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
