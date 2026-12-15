import type {KeyboardEvent} from 'react';
import {getFocusableTreeWalker} from '@react-aria/focus';

import {matchesKeyboardEvent} from '@sentry/scraps/hotkey';

function isEscape(event: KeyboardEvent) {
  return matchesKeyboardEvent(
    event.nativeEvent,
    event.shiftKey ? 'Shift+Escape' : 'Escape'
  );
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
  if (event.defaultPrevented) {
    return;
  }
  const tab = matchesKeyboardEvent(event.nativeEvent, 'Tab');
  if (!tab && !isEscape(event)) {
    return;
  }
  // Text-only tooltips must leave Tab and Escape to the enclosing control.
  const first = getFocusableTreeWalker(overlay, {tabbable: true}).nextNode();
  if (!(first instanceof HTMLElement)) {
    return;
  }
  if (tab) {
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
  if (event.defaultPrevented || !(event.target instanceof HTMLElement)) {
    return;
  }
  if (dismiss && isEscape(event)) {
    moveFocus(event, trigger);
    dismiss();
    return;
  }

  const back = matchesKeyboardEvent(event.nativeEvent, 'Shift+Tab');
  if (!back && !matchesKeyboardEvent(event.nativeEvent, 'Tab')) {
    return;
  }
  const overlay = event.currentTarget;
  const walker = getFocusableTreeWalker(overlay, {tabbable: true, from: event.target});
  if (back) {
    if (!walker.previousNode()) {
      moveFocus(event, trigger);
    }
  } else if (!walker.nextNode()) {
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
}
