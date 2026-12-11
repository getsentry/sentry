import {useEffect, useEffectEvent, type RefObject} from 'react';
import {
  ariaHideOutside,
  useOverlay,
  useOverlayFocusContain,
  usePreventScroll,
  useUNSAFE_PortalContext,
  type AriaModalOverlayProps,
  type ModalOverlayAria,
} from '@react-aria/overlays';
import type {OverlayTriggerState} from '@react-stately/overlays';

import {useOverlayContext} from '@sentry/scraps/overlayContext';

/**
 * React Aria's `useModalOverlay`, but it makes only the app inert instead of
 * every node in the document. Nodes that browser extensions add to the body,
 * such as password manager prompts, stay usable.
 */
export function useModalOverlay(
  props: AriaModalOverlayProps,
  state: OverlayTriggerState,
  ref: RefObject<HTMLElement | null>
): ModalOverlayAria {
  const {getAppElement} = useOverlayContext();
  const {getContainer} = useUNSAFE_PortalContext();
  const {overlayProps, underlayProps} = useOverlay(
    {...props, isOpen: state.isOpen, onClose: state.close},
    ref
  );
  usePreventScroll({isDisabled: !state.isOpen});
  useOverlayFocusContain();

  const hideBackground = useEffectEvent((overlay: HTMLElement) => {
    // Inside another overlay, the background is the rest of its portal
    // container. Without a root, hide the page from assistive technology only.
    const root = getContainer?.() ?? getAppElement?.();
    return ariaHideOutside([overlay], root ? {root, shouldUseInert: true} : undefined);
  });

  useEffect(() => {
    const overlay = ref.current;
    if (!state.isOpen || !overlay) {
      return;
    }
    return hideBackground(overlay);
  }, [state.isOpen, ref]);

  return {modalProps: overlayProps, underlayProps};
}
