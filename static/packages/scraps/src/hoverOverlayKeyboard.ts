import type {KeyboardEvent} from 'react';
import {getFocusableTreeWalker} from '@react-aria/focus';

import {matchesKeyboardEvent} from '@sentry/scraps/hotkey';

function getOverlayKey({defaultPrevented, nativeEvent, shiftKey}: KeyboardEvent) {
  if (defaultPrevented) {
    return null;
  }
  const tab = shiftKey ? 'Shift+Tab' : 'Tab';
  if (matchesKeyboardEvent(nativeEvent, tab)) {
    return tab;
  }
  return matchesKeyboardEvent(nativeEvent, shiftKey ? 'Shift+Escape' : 'Escape')
    ? 'Escape'
    : null;
}

function moveFocus(event: KeyboardEvent, destination: HTMLElement) {
  event.preventDefault();
  event.stopPropagation();
  destination.focus();
}

export function handleTriggerKeyDown(
  event: KeyboardEvent<HTMLElement>,
  overlay: HTMLElement,
  dismiss?: () => void
) {
  const key = getOverlayKey(event);
  if (!key || key === 'Shift+Tab') {
    return;
  }
  // Text-only tooltips must leave Tab and Escape to the enclosing control.
  const first = getFocusableTreeWalker(overlay, {tabbable: true}).nextNode();
  if (!(first instanceof HTMLElement)) {
    return;
  }
  if (key === 'Tab') {
    moveFocus(event, first);
  } else if (dismiss) {
    event.preventDefault();
    event.stopPropagation();
    dismiss();
  }
}

// Treat the portal as if it followed the trigger. The browser handles Tab
// between controls inside the overlay.
export function handleOverlayKeyDown(
  event: KeyboardEvent<HTMLElement>,
  trigger: HTMLElement,
  dismiss?: () => void
) {
  const key = getOverlayKey(event);
  if (!key || !(event.target instanceof HTMLElement)) {
    return;
  }
  if (key === 'Escape') {
    if (dismiss) {
      moveFocus(event, trigger);
      dismiss();
    }
    return;
  }

  const overlay = event.currentTarget;
  const walker = getFocusableTreeWalker(overlay, {tabbable: true, from: event.target});
  const backwards = key === 'Shift+Tab';
  if (backwards ? walker.previousNode() : walker.nextNode()) {
    return;
  }
  if (backwards) {
    moveFocus(event, trigger);
    return;
  }

  const next = getFocusableTreeWalker(trigger.ownerDocument.body, {
    tabbable: true,
    from: trigger,
    accept: node => !overlay.contains(node),
  }).nextNode();
  if (next instanceof HTMLElement) {
    moveFocus(event, next);
    dismiss?.();
  }
}
