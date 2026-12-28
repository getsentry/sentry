import {useSyncExternalStore} from 'react';

import {localStorageWrapper} from 'sentry/utils/localStorage';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';

/**
 * Analytics XRay Mode: on/off state for each overlay, shared by the command
 * palette toggles and the overlay. Module-level rather than a context, because
 * the two live in unrelated parts of the tree.
 */

export type AnalyticsXRayMode = 'areas' | 'buttons';

const STORAGE_KEYS: Record<AnalyticsXRayMode, string> = {
  areas: 'analytics-xray-mode-enabled',
  buttons: 'analytics-xray-buttons-enabled',
};

// Read on first use, not at import, so code and tests that never open the
// overlay never touch localStorage.
const enabled: Partial<Record<AnalyticsXRayMode, boolean>> = {};
const listeners = new Set<() => void>();

function getEnabled(mode: AnalyticsXRayMode): boolean {
  enabled[mode] ??= localStorageWrapper.getItem(STORAGE_KEYS[mode]) === '1';
  return enabled[mode];
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setAnalyticsXRayEnabled(mode: AnalyticsXRayMode, next: boolean) {
  if (next === getEnabled(mode)) {
    return;
  }
  enabled[mode] = next;
  localStorageWrapper.setItem(STORAGE_KEYS[mode], next ? '1' : '0');
  for (const listener of listeners) {
    listener();
  }
}

export function useAnalyticsXRayEnabled(mode: AnalyticsXRayMode) {
  return useSyncExternalStore(subscribe, () => getEnabled(mode));
}

/**
 * Whether the current viewer may use Analytics XRay Mode. One hook so every
 * Analytics XRay command shares the same gate.
 */
export function useCanUseAnalyticsXRay(): boolean {
  return useIsSentryEmployee();
}

/**
 * Whether an Analytics XRay overlay is on for this viewer. A stale localStorage
 * value must not turn it on once access is gone: the palette toggle is the only
 * way to turn it off, and it is hidden without access.
 */
export function useAnalyticsXRayActive(mode: AnalyticsXRayMode): boolean {
  const isEnabled = useAnalyticsXRayEnabled(mode);
  const canUse = useCanUseAnalyticsXRay();
  return isEnabled && canUse;
}
