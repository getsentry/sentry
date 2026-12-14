/**
 * Find the clickable elements that send an analytics event on click, before
 * anyone clicks them.
 *
 * While the buttons overlay is on, scraps `Button`, `LinkButton` and `Link`
 * describe their analytics props in `data-analytics-*` attributes (see
 * `ClickTrackingInspectProvider`). The rules below mirror getsentry's
 * `useButtonTracking`, which decides what a click sends.
 */

import {isInViewport} from './areaScan';

export interface TrackedButton {
  element: Element;
  /**
   * The Reload event key. `null` for a button with no `analyticsEventKey`: it
   * sends `button_click.<page path>`, built from the route at click time.
   */
  eventKey: string | null;
  /** The Amplitude event name; `null` means the event goes to Reload only. */
  eventName: string | null;
  rect: DOMRect;
}

export function describeTrackedElement(
  element: Element
): Omit<TrackedButton, 'rect' | 'element'> | null {
  const clickType = element.getAttribute('data-analytics-click-type');
  const eventKey = element.getAttribute('data-analytics-event-key');
  const eventName = element.getAttribute('data-analytics-event-name');
  // Links without analytics props send nothing; every button sends at least
  // the default `button_click` event.
  if (clickType !== 'button' && !eventKey && !eventName) {
    return null;
  }
  return {eventKey, eventName};
}

function isUntracked(element: Element) {
  // Clicks on disabled or busy controls never reach the tracker.
  return element.matches(':disabled, [aria-disabled="true"], [aria-busy="true"]');
}

export function scanTrackedButtons(): TrackedButton[] {
  const found: TrackedButton[] = [];
  // While a modal is open (the command palette is one), only its own controls
  // are drawn, so outlines from the page behind the backdrop do not cover it.
  const dialogs = document.querySelectorAll('[aria-modal="true"]');
  const openDialog = dialogs.length ? dialogs[dialogs.length - 1] : null;
  for (const element of document.querySelectorAll('[data-analytics-click-type]')) {
    if (openDialog && !openDialog.contains(element)) {
      continue;
    }
    const description = describeTrackedElement(element);
    if (!description || isUntracked(element)) {
      continue;
    }
    const rect = element.getBoundingClientRect();
    if (isInViewport(rect)) {
      found.push({element, rect, ...description});
    }
  }
  return found;
}
