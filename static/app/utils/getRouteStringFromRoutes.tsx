import type {UIMatch} from 'react-router';

export function getRoutePattern(match: UIMatch | undefined): string | undefined {
  const handle = match?.handle;
  if (handle && typeof handle === 'object' && 'path' in handle) {
    return typeof handle.path === 'string' ? handle.path : undefined;
  }
  return undefined;
}

function getRegisteredRoutePattern(match: UIMatch): string | undefined {
  const {handle} = match;
  if (
    handle &&
    typeof handle === 'object' &&
    'registeredPath' in handle &&
    typeof handle.registeredPath === 'string'
  ) {
    return handle.registeredPath;
  }
  return getRoutePattern(match);
}

/**
 * Builds an unresolved route path from the last absolute pattern and its descendants.
 * Use the registered path when generating a destination for navigation.
 */
export function getRouteStringFromRoutes({
  matches,
  useRegisteredPath = false,
}: {
  matches: UIMatch[];
  useRegisteredPath?: boolean;
}): string {
  const paths = matches
    .map(useRegisteredPath ? getRegisteredRoutePattern : getRoutePattern)
    .filter((path): path is string => !!path);
  const lastAbsolutePathIndex = paths.findLastIndex(path => path.startsWith('/'));

  if (useRegisteredPath) {
    return `/${paths.slice(Math.max(lastAbsolutePathIndex, 0)).join('/')}`.replace(
      /\/+/g,
      '/'
    );
  }

  return paths.slice(lastAbsolutePathIndex).join('');
}
