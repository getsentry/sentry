import type {UIMatch} from 'react-router';

import {localStorageWrapper} from 'sentry/utils/localStorage';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';

/**
 * Route `handle` that opens the Seer Explorer sidebar when the route mounts, for
 * pages where Seer helps people get started:
 *
 *   {index: true, component: ..., handle: SEER_AUTO_OPEN_HANDLE}
 *
 * The provider reads it from the matched routes, so it knows whether a page
 * auto-opens Seer before the page's code has loaded.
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

const AUTO_OPEN_DISMISSED_KEY = 'seer-explorer-sidebar-auto-open-dismissed';

/**
 * Remembers whether the user last closed or opened the sidebar, so a closed
 * panel stays closed on every page and tab until the user opens it again.
 */
export function setSeerExplorerAutoOpenDismissed(dismissed: boolean) {
  try {
    if (dismissed) {
      localStorageWrapper.setItem(AUTO_OPEN_DISMISSED_KEY, 'true');
    } else {
      localStorageWrapper.removeItem(AUTO_OPEN_DISMISSED_KEY);
    }
  } catch {
    // Best effort: without storage the panel can still auto-open again.
  }
}

export function isSeerExplorerAutoOpenDismissed() {
  return localStorageWrapper.getItem(AUTO_OPEN_DISMISSED_KEY) === 'true';
}

// Kept in sessionStorage next to the open state, so a reload doesn't turn an
// untouched auto-opened panel into one the user kept.
const UNTOUCHED_AUTO_OPEN_KEY = 'seer-explorer-sidebar-untouched-auto-open';

/**
 * Whether the sidebar is open only because a route auto-opened it and the user
 * hasn't touched it since. Such a panel closes again on a route that doesn't
 * auto-open it.
 */
export function isUntouchedAutoOpen() {
  return sessionStorageWrapper.getItem(UNTOUCHED_AUTO_OPEN_KEY) === 'true';
}

export function setUntouchedAutoOpen(untouched: boolean) {
  try {
    if (untouched) {
      sessionStorageWrapper.setItem(UNTOUCHED_AUTO_OPEN_KEY, 'true');
    } else {
      sessionStorageWrapper.removeItem(UNTOUCHED_AUTO_OPEN_KEY);
    }
  } catch {
    // Best effort: without storage the panel just stays open on other pages.
  }
}
