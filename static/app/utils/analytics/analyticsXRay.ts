import {useSyncExternalStore} from 'react';

import {localStorageWrapper} from 'sentry/utils/localStorage';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';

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

/**
 * Whether the current viewer may use Analytics XRay Mode. One hook so every
 * Analytics XRay command shares the same gate.
 */
export function useCanUseAnalyticsXRay(): boolean {
  return useIsSentryEmployee();
}

/**
 * Whether Analytics XRay Mode is on for this viewer. A stale localStorage value
 * must not turn it on once access is gone: the palette toggle is the only way
 * to turn it off, and it is hidden without access.
 */
export function useAnalyticsXRayActive(): boolean {
  const isEnabled = useAnalyticsXRayEnabled();
  const canUse = useCanUseAnalyticsXRay();
  return isEnabled && canUse;
}
