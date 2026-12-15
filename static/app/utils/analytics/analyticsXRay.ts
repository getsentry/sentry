import {useSyncExternalStore} from 'react';

import {localStorageWrapper} from 'sentry/utils/localStorage';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';

/**
 * Analytics XRay Mode: on/off state for each overlay, plus captured events,
 * shared between the analytics sinks, the command palette toggles, and the
 * overlay.
 *
 * Module-level rather than a context: the analytics sink runs outside React,
 * and the toggle and the overlay live in unrelated parts of the tree.
 */

export type AnalyticsXRayMode = 'areas' | 'buttons';

const STORAGE_KEYS: Record<AnalyticsXRayMode, string> = {
  areas: 'analytics-xray-mode-enabled',
  buttons: 'analytics-xray-buttons-enabled',
};
const MAX_CAPTURED_EVENTS = 100;

type EventMap = Record<string, string | null>;

const registeredEventMaps: EventMap[] = [];

/**
 * Called once per analytics function factory. Keeping a reference is O(1) at
 * startup; the merged key list is only built when the overlay asks for it.
 */
export function registerAnalyticsEventMap(eventMap: EventMap) {
  registeredEventMaps.push(eventMap);
}

/**
 * Every event key that a `makeAnalyticsFunction` tracker knows, mapped to its
 * Amplitude name (`null` when the event goes to Reload only).
 */
export function getKnownAnalyticsEvents(): Map<string, string | null> {
  const known = new Map<string, string | null>();
  for (const eventMap of registeredEventMaps) {
    for (const [key, name] of Object.entries(eventMap)) {
      known.set(key, name);
    }
  }
  return known;
}

export interface CapturedAnalyticsEvent {
  eventKey: string | undefined;
  eventName: string | null | undefined;
  id: number;
  params: Record<string, unknown>;
  /**
   * The element the user interacted with, when the event was tracked while a
   * DOM event was being dispatched.
   */
  target: Element | null;
  time: number;
}

// Read on first use, not at import: every analytics function imports this
// module, so an import-time read runs in code and tests that never use it.
const enabled: Partial<Record<AnalyticsXRayMode, boolean>> = {};

function getEnabled(mode: AnalyticsXRayMode): boolean {
  enabled[mode] ??= localStorageWrapper.getItem(STORAGE_KEYS[mode]) === '1';
  return enabled[mode];
}

// Set by the overlay gate once the user is allowed to see the overlay, so a
// stale localStorage value never makes the sink keep events for nobody.
let capturing = false;
let events: CapturedAnalyticsEvent[] = [];
let nextId = 1;
const listeners = new Set<() => void>();

function emitChange() {
  for (const listener of listeners) {
    listener();
  }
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
  // Captured events belong to the main (areas) mode.
  if (mode === 'areas' && !next) {
    events = [];
  }
  emitChange();
}

export function toggleAnalyticsXRay(mode: AnalyticsXRayMode) {
  setAnalyticsXRayEnabled(mode, !getEnabled(mode));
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

export function setAnalyticsXRayCapturing(next: boolean) {
  capturing = next;
  if (!next && events.length) {
    events = [];
    emitChange();
  }
}

export function isAnalyticsXRayCapturing() {
  return capturing;
}

export function useCapturedAnalyticsEvents() {
  return useSyncExternalStore(subscribe, () => events);
}

const INTERACTION_EVENT_TYPES = new Set([
  'click',
  'auxclick',
  'pointerdown',
  'pointerup',
  'mousedown',
  'mouseup',
  'keydown',
  'keyup',
  'change',
  'input',
  'submit',
]);

/**
 * `window.event` is set while a DOM listener runs, React's delegated handlers
 * included. A tracker called synchronously from an `onClick` can be tied to
 * the clicked element without any change at the call site.
 */
function currentInteractionTarget(): Element | null {
  // Deprecated but supported by every target browser, and the only way to
  // read the in-flight event without changing each call site.
  const domEvent = window.event;
  if (!domEvent || !INTERACTION_EVENT_TYPES.has(domEvent.type)) {
    return null;
  }
  return domEvent.target instanceof Element ? domEvent.target : null;
}

export function recordAnalyticsXRayEvent({
  eventKey,
  eventName,
  organization,
  ...params
}: Record<string, unknown> & {
  eventKey?: string;
  eventName?: string | null;
  organization?: unknown;
}) {
  // The full Organization object adds noise and nothing a reviewer needs.
  const organizationSlug =
    organization && typeof organization === 'object' && 'slug' in organization
      ? organization.slug
      : organization;

  const captured: CapturedAnalyticsEvent = {
    id: nextId++,
    eventKey,
    eventName,
    params: {organization: organizationSlug, ...params},
    target: currentInteractionTarget(),
    time: Date.now(),
  };
  events = [captured, ...events].slice(0, MAX_CAPTURED_EVENTS);
  emitChange();
  logToConsole(captured);
}

const CONSOLE_BADGE_STYLE =
  'background: #e1567c; color: #fff; border-radius: 3px; padding: 0 4px;';

/**
 * The console is the event log: it holds every event without covering the
 * page, and production builds keep `console.log`. The target is logged as a
 * DOM node so devtools can reveal the element that emitted the event.
 */
function logToConsole({eventKey, eventName, params, target}: CapturedAnalyticsEvent) {
  // oxlint-disable-next-line no-console -- opt-in debug output for staff
  console.log(
    '%cAnalytics XRay%c %s %s',
    CONSOLE_BADGE_STYLE,
    '',
    eventKey,
    eventName ? `"${eventName}"` : '(Reload only)',
    {params, target: target ?? 'no interaction (effect, timer or request)'}
  );
}
