import type {Location} from 'history';
import {RouterFixture, type InjectedRouter} from 'sentry-fixture/routerFixture';

import type {PlainRoute} from 'sentry/types/legacyReactRouter';

export interface RouteComponentProps<
  P = Record<string, string | undefined>,
  R = Record<string, string | undefined>,
  ComponentProps = any,
  Q = any,
> {
  location: Location<Q>;
  params: P;
  route: PlainRoute<ComponentProps>;
  routeParams: R;
  router: InjectedRouter;
  routes: PlainRoute[];
}

export function RouteComponentPropsFixture<
  QueryParams extends Record<string, string | undefined>,
  RouteParams extends Record<string, string | undefined>,
>(
  params: Partial<RouteComponentProps<QueryParams, RouteParams>> = {}
): RouteComponentProps<QueryParams, RouteParams> {
  const router = RouterFixture(params);
  return {
    location: router.location,
    params: router.params as QueryParams & RouteParams,
    routes: router.routes,
    route: router.routes[0]!,
    routeParams: router.params as RouteParams,
    router,
  };
}
