import type {UIMatch} from 'react-router';

export function getRoutePattern(match: UIMatch | undefined): string | undefined {
  const handle = match?.handle;
  if (handle && typeof handle === 'object' && 'path' in handle) {
    return typeof handle.path === 'string' ? handle.path : undefined;
  }
  return undefined;
}

/**
 * Builds an unresolved route path from the last absolute pattern and its descendants.
 */
export function getRouteStringFromRoutes({matches}: {matches: UIMatch[]}): string {
  const paths = matches.map(getRoutePattern).filter((path): path is string => !!path);
  const lastAbsolutePathIndex = paths.findLastIndex(path => path.startsWith('/'));

  return paths.slice(lastAbsolutePathIndex).join('');
}
