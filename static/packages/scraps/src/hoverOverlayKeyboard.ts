import type {KeyboardEvent} from 'react';
import {getFocusableTreeWalker, isFocusable} from '@react-aria/focus';

import {matchesKeyboardEvent} from '@sentry/scraps/hotkey';

function firstTabbable(container: HTMLElement) {
  const first = getFocusableTreeWalker(container, {tabbable: true}).nextNode();
  return first instanceof HTMLElement ? first : null;
}

// A hover can open the overlay before the control inside a wrapper receives focus.
export function getFocusTarget(trigger: HTMLElement, focused: HTMLElement | null) {
  if (focused && trigger.contains(focused) && isFocusable(focused)) {
    return focused;
  }
  return isFocusable(trigger) ? trigger : firstTabbable(trigger);
}

function moveFocus(event: KeyboardEvent, destination: HTMLElement) {
  event.preventDefault();
  event.stopPropagation();
  destination.focus();
}

export function handleTriggerTab(event: KeyboardEvent, overlay: HTMLElement) {
  if (event.defaultPrevented || !matchesKeyboardEvent(event.nativeEvent, 'Tab')) {
    return;
  }
  const first = firstTabbable(overlay);
  if (
    !first ||
    !(event.target instanceof HTMLElement) ||
    !event.currentTarget.contains(event.target)
  ) {
    return;
  }

  const walker = getFocusableTreeWalker(event.currentTarget, {tabbable: true});
  walker.currentNode = event.target;
  if (!walker.nextNode()) {
    moveFocus(event, first);
  }
}

// Tab enters the overlay after the last trigger control. Once the overlay
// closes, Shift+Tab from the next page control returns directly to the trigger.
// The browser handles Tab between controls inside the overlay.
export function handleOverlayTab(
  event: KeyboardEvent<HTMLElement>,
  getTrigger: () => HTMLElement | null,
  dismiss: () => void
) {
  if (
    event.defaultPrevented ||
    !(event.target instanceof HTMLElement) ||
    !matchesKeyboardEvent(event.nativeEvent, event.shiftKey ? 'Shift+Tab' : 'Tab')
  ) {
    return;
  }
  const overlay = event.currentTarget;
  const walker = getFocusableTreeWalker(overlay, {tabbable: true, from: event.target});
  if (event.shiftKey ? walker.previousNode() : walker.nextNode()) {
    return;
  }
  const trigger = getTrigger();
  if (!trigger) {
    return;
  }
  if (event.shiftKey) {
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
    dismiss();
  }
}
