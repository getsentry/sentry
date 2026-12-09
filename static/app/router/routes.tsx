import type {RouteObject} from 'react-router';

import {routes as adminRoutes} from './sections/admin';
import {routes as alertRoutes} from './sections/alerts';
import {routes as authRoutes} from './sections/auth';
import {routes as dashboardRoutes} from './sections/dashboards';
import {routes as exploreRoutes} from './sections/explore';
import {routes as insightsRoutes} from './sections/insights';
import {routes as issueRoutes} from './sections/issues';
import {routes as legacyRoutes} from './sections/legacy';
import {routes as preprodRoutes} from './sections/preprod';
import {routes as projectRoutes} from './sections/projects';
import {routes as publicRoutes} from './sections/public';
import {routes as rootRoutes} from './sections/root';
import {routes as seerRoutes} from './sections/seer';
import {routes as settingsRoutes} from './sections/settings';
import {routes as statsRoutes} from './sections/stats';
import {
  ROUTE_SECTION_NAMES,
  type RouteSectionName,
  type SectionRoutes,
} from './routeSectionManifest';
import {translateRouteSection} from './routeSections';
import {buildShellRoutes} from './shellRoutes';

// # Where routes live
//
// The app boots with the shell routes (./shellRoutes) only. Everything else is
// split into route sections (./sections/*) that the router fetches the first
// time the user navigates into one, see ./routeSectionManifest.
//
// To add a route, add it to the section owning its first path segment. A new
// first segment also has to be listed in that section's `segments` in
// ./routeSectionManifest (routeSections.spec.tsx fails when it is missing).
//
// ## Formatting
//
// There are intentionally NO blank lines within route tree blocks. This makes
// it easier to navigate the files with your editors shortcuts to jump between
// 'paragraphs' of code.
//
// ## Lazy loading
//
// Most routes render `make(() => import(...))` components, so the component
// for a route is only loaded when the route is rendered.
//
// ## Hooks
//
// `routeHook()` routes placed within the trees allow additional routes to be
// added to the application via the override registry.
const SECTION_BUILDERS: Record<RouteSectionName, () => SectionRoutes> = {
  admin: adminRoutes,
  alerts: alertRoutes,
  auth: authRoutes,
  dashboards: dashboardRoutes,
  explore: exploreRoutes,
  insights: insightsRoutes,
  issues: issueRoutes,
  legacy: legacyRoutes,
  preprod: preprodRoutes,
  projects: projectRoutes,
  public: publicRoutes,
  root: rootRoutes,
  seer: seerRoutes,
  settings: settingsRoutes,
  stats: statsRoutes,
};

function findRoute(routes: RouteObject[], id: string): RouteObject | undefined {
  for (const route of routes) {
    const found = route.id === id ? route : findRoute(route.children ?? [], id);
    if (found) {
      return found;
    }
  }
  return undefined;
}

/**
 * Builds the complete route table: the shell routes with every route section
 * mounted. This imports every section, so the app itself must not import it
 * statically. It is for tooling, tests and features that need to know about
 * routes the router has not loaded yet.
 */
export function buildRoutes(): RouteObject[] {
  const routes = buildShellRoutes();

  for (const name of ROUTE_SECTION_NAMES) {
    for (const slot of translateRouteSection(name, SECTION_BUILDERS[name]())) {
      findRoute(routes, slot.id)!.children!.push(...slot.routes);
    }
  }

  return routes;
}
