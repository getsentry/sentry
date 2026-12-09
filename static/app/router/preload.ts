import {matchRoutes, parsePath, type RouteObject, type To} from 'react-router';
import * as Sentry from '@sentry/react';

import {PRELOAD_HANDLE} from './preloadHandle';
import {getRouteSectionNames} from './routeSectionManifest';
import {isRouteSectionRequested, loadRouteSection} from './routeSections';

export {PRELOAD_HANDLE};

function preloadMatchedRoutes(routeConfig: RouteObject[], to: To) {
  try {
    const matches = matchRoutes(routeConfig, to);

    if (matches && matches.length > 0) {
      for (const match of matches) {
        const routeHandle = match.route.handle;

        if (
          routeHandle &&
          typeof routeHandle === 'object' &&
          PRELOAD_HANDLE in routeHandle
        ) {
          routeHandle[PRELOAD_HANDLE]?.().catch((error: unknown) => {
            Sentry.logger.warn(`Preload failed for route: ${match.route.path}`, {error});
          });
        }
      }
    }
  } catch (error) {
    Sentry.logger.warn('Error during route preloading', {error});
  }
}

/**
 * Preloads the components of the routes matching `to`. When `to` points into
 * a route section that has not been fetched yet, the section is fetched first
 * and matched on its own, since it is only mounted once the user navigates.
 */
export function preload(routeConfig: RouteObject[], to: To) {
  preloadMatchedRoutes(routeConfig, to);

  const pathname = typeof to === 'string' ? parsePath(to).pathname : to.pathname;

  for (const name of getRouteSectionNames(pathname ?? '')) {
    if (isRouteSectionRequested(name)) {
      continue;
    }
    loadRouteSection(name)
      .then(slots => {
        preloadMatchedRoutes(
          slots.flatMap(slot => slot.routes),
          to
        );
      })
      .catch((error: unknown) => {
        Sentry.logger.warn(`Preload failed for route section: ${name}`, {error});
      });
  }
}
