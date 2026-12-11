import {useSyncExternalStore} from 'react';

import {localStorageWrapper} from 'sentry/utils/localStorage';

/**
 * Analytics XRay Mode: on/off state shared by the command palette toggle and
 * the overlay. Module-level rather than a context, because the two live in
 * unrelated parts of the tree.
 */

const STORAGE_KEY = 'analytics-xray-mode-enabled';

// Read on first use, not at import, so code and tests that never open the
// overlay never touch localStorage.
let enabled: boolean | null = null;
const listeners = new Set<() => void>();

function getEnabled(): boolean {
  enabled ??= localStorageWrapper.getItem(STORAGE_KEY) === '1';
  return enabled;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setAnalyticsXRayEnabled(next: boolean) {
  if (next === getEnabled()) {
    return;
  }
  enabled = next;
  localStorageWrapper.setItem(STORAGE_KEY, next ? '1' : '0');
  for (const listener of listeners) {
    listener();
  }
}

export function useAnalyticsXRayEnabled() {
  return useSyncExternalStore(subscribe, getEnabled);
}
