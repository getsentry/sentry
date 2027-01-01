import {matchRoutes, type RouteObject} from 'react-router';

import {USING_CUSTOMER_DOMAIN} from 'sentry/constants';
import {t} from 'sentry/locale';

import {isRedirectRoute, matchesKnownRoute} from './matchesKnownRoute';

interface KnownResources {
  projectSlugs: Set<string>;
  orgSlug?: string;
}

interface SuggestedRoute {
  /**
   * A short name for the page, such as `auth tokens`.
   */
  label: string;
  path: string;
}

/**
 * Finds the closest page to a URL that turned out to be missing: the same path with
 * its typos fixed, or else its nearest parent. Only returns pages that can't be
 * missing themselves.
 */
export function suggestRoute(
  routeConfig: RouteObject[],
  pathname: string,
  known: KnownResources
): SuggestedRoute | null {
  const segments = pathname.split('/').filter(Boolean);
  const patterns = getRoutePatterns(routeConfig);
  // Not normalizeUrl, which takes a mistyped `/settings/` page for an org slug.
  if (USING_CUSTOMER_DOMAIN && segments[1] === known.orgSlug) {
    if (segments[0] === 'organizations') {
      segments.splice(0, 2);
    } else if (
      segments[0] === 'settings' &&
      // A slug can also be the name of a settings page, such as `members`.
      !patterns.some(([root, page]) => root === 'settings' && page === known.orgSlug)
    ) {
      segments.splice(1, 1);
    }
  }

  for (let depth = segments.length; depth > 0; depth--) {
    const prefix = segments.slice(0, depth);
    const candidates = patterns
      .filter(pattern => pattern.length === depth)
      .map(pattern => correctTypos(prefix, pattern))
      .filter(candidate => candidate !== null)
      .sort((a, b) => a.distance - b.distance);

    // The full path is the page that's missing, so only its parents can match as is.
    if (depth < segments.length) {
      candidates.unshift({distance: 0, path: toPath(prefix)});
    }

    const match = candidates.find(({path}) =>
      isSafeDestination(routeConfig, path, known)
    );
    if (match) {
      return {label: getLabel(match.path, known), path: match.path};
    }
  }

  return null;
}

/**
 * Whether a path leads to a page that exists. Anything we can't check without
 * loading it, such as an issue ID, counts as missing.
 */
function isSafeDestination(
  routeConfig: RouteObject[],
  path: string,
  {orgSlug, projectSlugs}: KnownResources
): boolean {
  if (!matchesKnownRoute(routeConfig, path)) {
    return false;
  }

  const match = matchRoutes(routeConfig, path)?.at(-1);
  // A leaf with children is a layout without an index page, which renders blank.
  if (!match || match.route.children?.length || isRedirectRoute(match.route)) {
    return false;
  }

  return Object.entries(match.params).every(([name, value]) => {
    switch (name) {
      case 'orgId':
        return value === orgSlug;
      case 'projectId':
        return value !== undefined && projectSlugs.has(value);
      default:
        return false;
    }
  });
}

function getLabel(path: string, {orgSlug, projectSlugs}: KnownResources): string {
  const [parent, name = ''] = ['', ...path.split('/').filter(Boolean)].slice(-2);
  // Slugs can be long, so name the kind of page instead. A slug can also match a page
  // name, such as `security`, so check where it is in the path.
  if (parent === 'projects' && projectSlugs.has(name)) {
    return t('project');
  }
  // Customer domains leave the organization out of the path.
  if (
    !USING_CUSTOMER_DOMAIN &&
    (parent === 'organizations' || parent === 'settings') &&
    name === orgSlug
  ) {
    return t('organization');
  }
  return name.replaceAll('-', ' ');
}

function getRoutePatterns(routes: RouteObject[], parent: string[] = []): string[][] {
  return routes.flatMap(({path = '', children}) => {
    const own = path.split('/').filter(Boolean);
    const pattern = path.startsWith('/') ? own : [...parent, ...own];
    return [pattern, ...(children ? getRoutePatterns(children, pattern) : [])];
  });
}

function correctTypos(segments: string[], pattern: string[]) {
  let distance = 0;
  const corrected: string[] = [];

  for (const [index, expected] of pattern.entries()) {
    const actual = segments[index] ?? '';
    if (expected.startsWith(':')) {
      corrected.push(actual);
      continue;
    }
    const typos = getEditDistance(actual.toLowerCase(), expected.toLowerCase());
    // Allow one typo per three letters so that short words don't match each other.
    if (typos > Math.min(2, Math.floor(expected.length / 3))) {
      return null;
    }
    distance += typos;
    corrected.push(expected);
  }

  return distance > 0 ? {distance, path: toPath(corrected)} : null;
}

function toPath(segments: string[]) {
  return `/${segments.join('/')}/`;
}

function getEditDistance(a: string, b: string): number {
  let previous = Array.from({length: b.length + 1}, (_, i) => i);
  for (const [i, charA] of [...a].entries()) {
    const current = [i + 1];
    for (const [j, charB] of [...b].entries()) {
      current.push(
        Math.min(
          (previous[j + 1] ?? 0) + 1,
          (current[j] ?? 0) + 1,
          (previous[j] ?? 0) + (charA === charB ? 0 : 1)
        )
      );
    }
    previous = current;
  }
  return previous.at(-1) ?? 0;
}
