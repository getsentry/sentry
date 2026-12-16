import {useEffect, useEffectEvent, useRef, type RefObject} from 'react';
import {
  ariaHideOutside,
  useOverlay,
  useOverlayFocusContain,
  usePreventScroll,
  useUNSAFE_PortalContext,
  type ModalOverlayAria,
} from '@react-aria/overlays';
import {useIsPresent} from 'motion/react';

import {useOverlayContext} from '@sentry/scraps/overlayContext';

interface ModalOverlayOptions {
  panelRef: RefObject<HTMLElement | null>;
  underlayRef: RefObject<HTMLElement | null>;
  onBackdropClick?: (element: HTMLElement) => void;
  onEscape?: () => void;
}

export function useModalOverlay({
  panelRef,
  underlayRef,
  onBackdropClick,
  onEscape,
}: ModalOverlayOptions): ModalOverlayAria {
  const isPresent = useIsPresent();
  const {getAppElement} = useOverlayContext();
  const {getContainer} = useUNSAFE_PortalContext();
  // React Aria uses one onClose for both interactions. Record the target
  // before it calls onClose so the modal can report why it closed.
  const backdropTarget = useRef<HTMLElement | null>(null);
  const {overlayProps, underlayProps} = useOverlay(
    {
      isOpen: isPresent,
      isDismissable: !!onBackdropClick,
      isKeyboardDismissDisabled: !isPresent || !onEscape,
      // React Aria stops propagation for matching presses. Leave tooltips and
      // browser extension prompts alone, even when they are outside the panel.
      shouldCloseOnInteractOutside(element) {
        if (element !== underlayRef.current) {
          return false;
        }
        backdropTarget.current = underlayRef.current;
        return true;
      },
      onClose() {
        if (backdropTarget.current) {
          onBackdropClick?.(backdropTarget.current);
        } else {
          onEscape?.();
        }
      },
    },
    panelRef
  );
  usePreventScroll({isDisabled: !isPresent});
  useOverlayFocusContain();

  const hideBackground = useEffectEvent((overlay: HTMLElement) => {
    // Inside another overlay, the background is the rest of its portal
    // container. Without a root, hide the page from assistive technology only.
    const root = getContainer?.() ?? getAppElement?.();
    return ariaHideOutside([overlay], root ? {root, shouldUseInert: true} : undefined);
  });

  useEffect(() => {
    const overlay = underlayRef.current;
    if (!isPresent || !overlay) {
      return;
    }
    return hideBackground(overlay);
  }, [isPresent, underlayRef]);

  return {
    modalProps: {
      ...overlayProps,
      onKeyDown(event) {
        if (event.defaultPrevented || event.key !== 'Escape') {
          return;
        }
        backdropTarget.current = null;
        overlayProps.onKeyDown?.(event);
      },
    },
    underlayProps,
  };
}
