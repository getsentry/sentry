import {getOverride} from 'sentry/overrideRegistry';
import type {OverrideName} from 'sentry/types/overrides';

import type {SentryRouteObject} from './types';

export function routeHook(name: OverrideName): SentryRouteObject {
  return getOverride(name)?.() ?? {};
}
