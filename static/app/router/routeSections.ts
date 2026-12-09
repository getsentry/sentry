import type {PatchRoutesOnNavigationFunction, RouteObject} from 'react-router';

import {retryableImport} from 'sentry/utils/retryableImport';

import {
  FALLBACK_ROUTE_SECTION,
  getRouteSectionNames,
  ROUTE_SECTIONS,
  routeSlotId,
  type RouteSectionName,
  type SectionRoutes,
} from './routeSectionManifest';
import {translateSentryRoute} from './translateSentryRoute';

export const NOT_FOUND_ROUTE_ID = 'not-found';

interface SlotRoutes {
  /**
   * The id of the shell route the routes are mounted under
   */
  id: string;
  routes: RouteObject[];
}

export function translateRouteSection(
  name: RouteSectionName,
  routes: SectionRoutes
): SlotRoutes[] {
  return ROUTE_SECTIONS[name].slots.map(slot => ({
    id: routeSlotId(name, slot),
    routes: (routes[slot] ?? []).map(translateSentryRoute),
  }));
}

const loadedSections = new Map<RouteSectionName, Promise<SlotRoutes[]>>();

export function isRouteSectionRequested(name: RouteSectionName) {
  return loadedSections.has(name);
}

/**
 * Fetches and builds a route section. Sections are built once per page load.
 */
export function loadRouteSection(name: RouteSectionName): Promise<SlotRoutes[]> {
  let promise = loadedSections.get(name);

  if (!promise) {
    promise = retryableImport(() =>
      ROUTE_SECTIONS[name].load().then(module => ({default: module.routes}))
    ).then(module => translateRouteSection(name, module.default()));
    promise.catch(() => loadedSections.delete(name));
    loadedSections.set(name, promise);
  }

  return promise;
}

type MatchRoutes = (pathname: string) => Array<{route: {id?: string}}> | null;

/**
 * Builds the router's `patchRoutesOnNavigation` handler. Before a navigation
 * completes it mounts the route sections that may match the destination, so
 * the router resolves the same route it would with the complete route table.
 *
 * `matchRoutes` must match against the router's current routes.
 */
export function createPatchRoutesOnNavigation(
  matchRoutes: MatchRoutes
): PatchRoutesOnNavigationFunction {
  const patched = new Set<RouteSectionName>();

  return async function patchRoutesOnNavigation({path, patch, signal}) {
    async function mount(names: RouteSectionName[]) {
      const pending = names.filter(name => !patched.has(name));
      const sections = await Promise.all(pending.map(loadRouteSection));

      // The router ignores patches from an interrupted navigation
      if (signal.aborted) {
        return;
      }

      pending.forEach((name, index) => {
        if (patched.has(name)) {
          return;
        }
        patched.add(name);
        for (const slot of sections[index]!) {
          patch(slot.id, slot.routes);
        }
      });
    }

    await mount(getRouteSectionNames(path));

    if (
      !patched.has(FALLBACK_ROUTE_SECTION) &&
      matchRoutes(path)?.at(-1)?.route.id === NOT_FOUND_ROUTE_ID
    ) {
      await mount([FALLBACK_ROUTE_SECTION]);
    }
  };
}
