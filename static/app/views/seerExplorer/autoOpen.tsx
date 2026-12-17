import type {UIMatch} from 'react-router';

/**
 * Route `handle` that shows the Seer Explorer sidebar on the route, for
 * pages where Seer helps people get started:
 *
 *   {index: true, component: ..., handle: SEER_AUTO_OPEN_HANDLE}
 *
 * The provider reads it from the matched routes, so it knows whether a page
 * auto-opens Seer before the page's code has loaded, and hides the panel again
 * on other routes unless the user used it.
 */
export const SEER_AUTO_OPEN_HANDLE = {seerAutoOpen: true};

export function routeAutoOpensSeerExplorer(matches: UIMatch[]): boolean {
  const handle = matches.at(-1)?.handle;
  return (
    typeof handle === 'object' &&
    handle !== null &&
    'seerAutoOpen' in handle &&
    handle.seerAutoOpen === true
  );
}

export const AUTO_OPEN_DISMISSED_KEY = 'seer-explorer-sidebar-auto-open-dismissed';
