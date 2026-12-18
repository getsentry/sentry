import {useEffect, type RefObject} from 'react';
import {getFocusableTreeWalker} from '@react-aria/focus';
import {focusWithoutScrolling} from '@react-aria/utils';

/**
 * Focuses the first tabbable element in the overlay on open, or the overlay
 * itself when it has none, unless something inside already has focus.
 */
export function useOverlayInitialFocus(ref: RefObject<HTMLElement | null>) {
  // Wait for React Aria to register the focus scope in a layout effect.
  useEffect(() => {
    const container = ref.current;
    if (
      !container ||
      container.contains(container.ownerDocument.activeElement) ||
      container.closest('[inert], [aria-hidden="true"]')
    ) {
      return;
    }

    const descendant = getFocusableTreeWalker(container, {tabbable: true}).firstChild();

    // Focus synchronously. Deferred focus can leave focus on the document body
    // when React Aria makes the rest of the page inert.
    if (descendant instanceof HTMLElement) {
      descendant.focus();
    } else {
      focusWithoutScrolling(container);
    }
  }, [ref]);
}
