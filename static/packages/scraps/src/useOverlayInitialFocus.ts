import {useEffect, type RefObject} from 'react';
import {getFocusableTreeWalker} from '@react-aria/focus';
import {focusWithoutScrolling} from '@react-aria/utils';

type InitialFocusOptions = {
  target: 'container' | 'first-tabbable';
  scrollIntoView?: boolean;
};

export function useOverlayInitialFocus(
  ref: RefObject<HTMLElement | null>,
  {target, scrollIntoView = false}: InitialFocusOptions
) {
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

    const descendant =
      target === 'first-tabbable'
        ? getFocusableTreeWalker(container, {tabbable: true}).firstChild()
        : null;

    // Focus synchronously. Deferred focus can leave focus on the document body
    // when React Aria makes the rest of the page inert.
    if (descendant instanceof HTMLElement && scrollIntoView) {
      descendant.focus();
    } else {
      focusWithoutScrolling(descendant instanceof HTMLElement ? descendant : container);
    }
  }, [ref, scrollIntoView, target]);
}
