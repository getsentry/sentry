import type {SentryRouteObject} from './types';

/**
 * A position in the shell route tree that route sections are mounted at.
 *
 * - `public`: unauthenticated pages inside the app body
 * - `auth`: login and OAuth pages, which bring their own layout
 * - `root`: authenticated pages outside of an organization layout
 * - `org`: pages inside the organization layout (navigation, top bar)
 * - `app`: authenticated routes without any layout (legacy redirects)
 */
export type RouteSlot = 'public' | 'auth' | 'root' | 'org' | 'app';

export type SectionRoutes = Partial<Record<RouteSlot, SentryRouteObject[]>>;

interface RouteSection {
  load: () => Promise<{routes: () => SectionRoutes}>;
  /**
   * The first path segment of every route in the section, ignoring a leading
   * `/organizations/:orgId/`. Kept in sync with the section's routes by
   * routeSections.spec.tsx.
   */
  segments: readonly string[];
  slots: readonly RouteSlot[];
}

/**
 * The route table is split into sections that are fetched when the user first
 * navigates to (or hovers a link into) one of their `segments`, so the app
 * shell does not ship every route definition.
 *
 * Sections are mounted in the order they are listed here.
 */
export const ROUTE_SECTIONS = {
  public: {
    slots: ['public'],
    segments: ['', 'join-request', 'share', 'unsubscribe'],
    load: () => import('./sections/public'),
  },
  auth: {
    slots: ['auth'],
    segments: ['accept', 'account', 'auth', 'oauth'],
    load: () => import('./sections/auth'),
  },
  root: {
    slots: ['root'],
    segments: [
      '',
      'accept-transfer',
      'account',
      'data-export',
      'debug',
      'disabled-member',
      'extensions',
      'onboarding',
      'restore',
      'scraps',
      'stories',
      'organizations/new',
      'relocation',
      'sentry-apps',
      'user-feedback',
    ],
    load: () => import('./sections/root'),
  },
  settings: {
    slots: ['org'],
    segments: ['settings'],
    load: () => import('./sections/settings'),
  },
  projects: {
    slots: ['org'],
    segments: ['projects'],
    load: () => import('./sections/projects'),
  },
  dashboards: {
    slots: ['org'],
    segments: ['', 'dashboard', 'dashboards'],
    load: () => import('./sections/dashboards'),
  },
  issues: {
    slots: ['org'],
    segments: ['feedback', 'inbox', 'issues'],
    load: () => import('./sections/issues'),
  },
  alerts: {
    slots: ['org'],
    segments: ['', 'alerts', 'monitors'],
    load: () => import('./sections/alerts'),
  },
  preprod: {
    slots: ['org'],
    segments: ['preprod'],
    load: () => import('./sections/preprod'),
  },
  explore: {
    slots: ['org'],
    segments: [
      'discover',
      'errors-v2',
      'explore',
      'profiling',
      'releases',
      'replays',
      'snapshots',
      'traces',
    ],
    load: () => import('./sections/explore'),
  },
  stats: {slots: ['org'], segments: ['stats'], load: () => import('./sections/stats')},
  insights: {
    slots: ['org'],
    segments: ['', 'insights', 'llm-monitoring', 'performance'],
    load: () => import('./sections/insights'),
  },
  seer: {slots: ['org'], segments: ['seer'], load: () => import('./sections/seer')},
  admin: {slots: ['org'], segments: ['manage'], load: () => import('./sections/admin')},
  legacy: {
    slots: ['org', 'app'],
    segments: [
      '',
      'getting-started',
      'api-keys',
      'members',
      'rate-limits',
      'repos',
      'teams',
      'user-feedback',
    ],
    load: () => import('./sections/legacy'),
  },
} satisfies Record<string, RouteSection>;

export type RouteSectionName = keyof typeof ROUTE_SECTIONS;

export const ROUTE_SECTION_NAMES = Object.keys(ROUTE_SECTIONS) as RouteSectionName[];

/**
 * Holds the routes whose first segment is a parameter (`/:orgId/...`). These
 * can match any path, so the section is loaded whenever nothing else matches.
 */
export const FALLBACK_ROUTE_SECTION: RouteSectionName = 'legacy';

const SECTIONS_BY_SEGMENT = new Map<string, RouteSectionName[]>();

for (const name of ROUTE_SECTION_NAMES) {
  for (const segment of ROUTE_SECTIONS[name].segments) {
    const names = SECTIONS_BY_SEGMENT.get(segment);
    if (names) {
      names.push(name);
    } else {
      SECTIONS_BY_SEGMENT.set(segment, [name]);
    }
  }
}

export function routeSlotId(name: RouteSectionName, slot: RouteSlot) {
  return `${name}:${slot}`;
}

function decodeSegment(segment: string) {
  try {
    return decodeURIComponent(segment).toLowerCase();
  } catch {
    return segment.toLowerCase();
  }
}

/**
 * The key a route path (or pattern) is filed under: its first segment, or the
 * one following `/organizations/:orgId/`.
 */
function getRouteSectionKeys(pathname: string): string[] {
  const [first, second, third] = pathname.split('/').filter(Boolean).map(decodeSegment);
  const keys = first === 'organizations' ? [`${first}/${second}`, third] : [first];
  const defined = keys.filter(key => key !== undefined);
  // The index route is filed under the empty key
  return defined.length ? defined : [''];
}

/**
 * The sections that may hold a route matching `pathname`.
 */
export function getRouteSectionNames(pathname: string): RouteSectionName[] {
  return getRouteSectionKeys(pathname).flatMap(key => SECTIONS_BY_SEGMENT.get(key) ?? []);
}
